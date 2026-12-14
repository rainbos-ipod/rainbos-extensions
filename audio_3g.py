"""What the audio extensions' 3G suites share (ticket 0250): building RainbOS 3G's core and an extension against
rainbos-3g, booting them in rainbow-emu --model 3g, the walks through 2.3's menus, and reading what the I2S output
played.

Importing this sets RAINBOS_MODEL to ipod-3g before firmware.py reads it, so the suites build against rainbos-3g,
found as RAINBOS_3G_FIRMWARE names it or beside this repository. rainbos-3g's core/paths.py finds Apple's
Firmware-2.2.3 (RAINBOW_STOCK), rainbow-emu (RAINBOW_EMU) and testlib. The firmware area comes from rainbos-3g's
core/area.py until the installer has the 3G's model entry (ticket 0187).
"""

import os
import shutil
import struct
import subprocess
import sys
import unittest
from pathlib import Path

# A run for another model (RAINBOS_MODEL set to something else) skips these suites rather than building the 3G core
# against that model's stock.
OTHER_MODEL = os.environ.get("RAINBOS_MODEL", "ipod-3g") != "ipod-3g"
os.environ["RAINBOS_MODEL"] = "ipod-3g"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from firmware import BUILD_EXT, CORE, FIRMWARE, ROOT  # noqa: E402,F401
from paths import EMU, STOCK, TESTLIB  # noqa: E402

RATE = 44100
# rainbos-3g's emulator probe for ticket 0250, which counts each core's instructions while a song plays.
PROBE = Path(os.environ.get("RAINBOW_AUDIO_PROBE_3G",
                            FIRMWARE / "research/0250-audio-path/probe/target/release/audio-probe-3g"))

# 2.3 shows its Language menu about 1 s after reset; Select chooses English and shows the main menu: Music, Extras,
# Settings, Shuffle Songs and Backlight.
BOOT = "wait 4s\npress select\nwait 1s\n"


def rows(n):
    """Moves the highlight n rows down, one turn at a time: 2.3 moves a row for every six steps of the touch wheel
    and keeps the rest of a turn for the next, so a turn of six is always one row, where one long turn can come out
    a row long."""
    return "turn 6\nwait 500ms\n" * n


# From the main menu: Settings, the third row.
TO_SETTINGS = rows(2) + "press select\nwait 1s\n"
# In Settings, from About: the row after Sound Check (About, Main Menu, Shuffle, Repeat, Backlight Timer, EQ, Sound
# Check), which shows at the bottom of the screen. Six turns, not seven: the turn that first scrolls Settings moves
# the highlight two rows (E).
AFTER_SOUND_CHECK = rows(6)
NEXT_ROW = rows(1)
TOGGLE = "press select\nwait 1s\n"
# Back from Settings to the main menu, to its top and down to Shuffle Songs, and play, recording from the press.
# The first turn after Menu can lose its row, and the turn to the top takes up whatever it left (E). Every song of a
# testlib tone library is the same tone, so whichever plays first does.
TOP = "turn -60\nwait 500ms\n"
PLAY = ("press menu\nwait 1500ms\n" + TOP + rows(3) + "record song.wav\npress select\nwait 2500ms\n"
        "record-stop\n")
# The same from the main menu as boot leaves it.
PLAY_FROM_BOOT = rows(3) + "record song.wav\npress select\nwait 2500ms\nrecord-stop\n"

# The LCD's rows, and Settings' bottom row, where the row after Sound Check shows highlighted, with its value.
SCREEN = range(128)
BOTTOM_ROW = range(108, 128)
VALUE_COLUMNS = range(100, 160)


def run(*cmd):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True)
    if r.returncode != 0:
        raise AssertionError(f"{' '.join(map(str, cmd))} failed:\n{r.stdout}{r.stderr}")
    return r.stdout


def build(work, *extensions):
    """Builds the core into work/core, each extension folder into work, and work/area.bin, Apple's firmware with the
    core. Skips the test when something it needs is missing, or when the run is for another model. Returns the area's
    path."""
    if OTHER_MODEL:
        raise unittest.SkipTest("RAINBOS_MODEL names another model; these are the 3G's suites")
    for p in (STOCK, EMU, TESTLIB):
        if not p.exists():
            raise unittest.SkipTest(f"{p} is missing; see rainbos-3g's core/test_e2e.py")
    work.mkdir(parents=True, exist_ok=True)
    run(sys.executable, CORE / "build.py", "--stock", STOCK, "--out", work / "core")
    for ext in extensions:
        run(sys.executable, *BUILD_EXT, "--stock", STOCK, "--out", work, ext)
    area = work / "area.bin"
    run(sys.executable, CORE / "area.py", "--stock", STOCK, "--patch", work / "core/rainbos-core.json", "--out", area)
    return area


def emulate(work, area, runs, at_once=4, power="battery"):
    """Boots each run, (disk, script) by name, on the area or, for a name starting "stock", Apple's firmware, a few
    at a time. Each leaves its disk as work/<name>.img and its screenshots and recordings in work/<name>/. Returns
    each run's log and the load.txt it left."""
    logs, loads, names = {}, {}, list(runs)
    for i in range(0, len(names), at_once):
        procs = {}
        for name in names[i:i + at_once]:
            disk, script = runs[name]
            (work / f"{name}.txt").write_text(script)
            out = work / name
            shutil.rmtree(out, ignore_errors=True)
            (work / f"{name}.img").unlink(missing_ok=True)
            out.mkdir()
            firmware = STOCK if name.startswith("stock") else area
            procs[name] = subprocess.Popen(
                [str(EMU), "--model", "3g", "--firmware", str(firmware), "--disk", str(work / disk), "--quiet",
                 "--power", power, "--script", str(work / f"{name}.txt"), "--out", str(out),
                 "--save-disk", str(work / f"{name}.img")],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for name, p in procs.items():
            output = p.communicate()[0]
            log = work / name / "run.log"
            logs[name] = output + (log.read_text() if log.exists() else "")
            loads[name] = cat(work / f"{name}.img", "RainbOS/load.txt", text=True)
    return logs, loads


def cat(disk, path, text=False):
    """A file on a disk image's volume, or None."""
    r = subprocess.run([str(TESTLIB), "cat", str(disk), path], capture_output=True, text=text)
    return r.stdout if r.returncode == 0 else None


def wav_frames(path):
    """The (left, right) frames of one of rainbow-emu's 16-bit stereo WAVs."""
    data = path.read_bytes()
    at = data.index(b"data") + 8
    n = (len(data) - at) // 4
    return list(struct.iter_unpack("<hh", data[at:at + 4 * n]))


def onset(frames, channel):
    """The first frame with sound in a channel."""
    return next(i for i, f in enumerate(frames) if f[channel])


def segments(frames, gap=100):
    """The stretches of sound in a recording, split at runs of at least gap silent frames."""
    out, start, quiet = [], None, 0
    for i, f in enumerate(frames):
        if f != (0, 0):
            if start is None:
                start = i
            quiet = 0
        elif start is not None:
            quiet += 1
            if quiet == gap:
                out.append(frames[start:i - gap + 1])
                start = None
    if start is not None:
        out.append(frames[start:])
    return out


def measure(work, area, disk, name, steps):
    """Runs the probe's steps on the area and disk; returns the instructions a second each core retired over the
    measure step, and the I2S frames played meanwhile."""
    out = work / name
    shutil.rmtree(out, ignore_errors=True)
    args = [a for step in steps.split() for a in ("--do", step)]
    run(PROBE, "run", "--firmware", area, "--disk", disk, "--out", out, *args)
    text = next(out.glob("*.busy.txt")).read_text()
    ms = int(text.split("virtual_ms ")[1].split()[0])
    per_s = {core: int(text.split(f"{core} instructions ")[1].split()[0]) * 1000 / ms for core in ("Cpu", "Cop")}
    return per_s, int(text.split("i2s_frames ")[1].split()[0])


# The probe's walk: boot, Settings, the row after Sound Check, `toggle` (press:select or nothing), back, Shuffle
# Songs, then {wait} ms before counting for 5 s. 2.3 runs the PP5002 at 80 MHz and then 64 MHz while a song starts
# and drops to 24 MHz about 7 s after the press (ticket 0250), so the count starts after that.
MEASURE = ("wait:4000 press:select " + "turn:6 " * 2 + "press:select " + "turn:6 " * 6 + "{toggle}press:menu turn:-60 "
           + "turn:6 " * 3 + "press:select wait:8000 measure:5000:play")
