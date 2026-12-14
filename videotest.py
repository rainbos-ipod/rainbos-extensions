"""What the extensions' Video suites share: building the RainbOS Video core and extensions for one Video model,
booting them in rainbow-emu, and the walks through 1.3's menus (ticket 0243).

A Video suite runs for the model RAINBOS_MODEL names, ipod-video-5g or ipod-video-5-5g, and skips for any other:

    RAINBOS_MODEL=ipod-video-5g python3 mono-audio/test_mono_audio_video.py
    RAINBOS_MODEL=ipod-video-5-5g python3 mono-audio/test_mono_audio_video.py

It finds rainbos-video through firmware.py (RAINBOS_VIDEO_FIRMWARE, else beside this repository), and Apple's
Firmware-13.6.3 or Firmware-25.6.3, rainbow-emu and testlib through rainbos-video's core/paths.py and their
variables. The core is the model's, built from rainbos-video's core/build.py and put in a firmware image with its
tools/firmware_image.py; rainbow-emu boots it as --model video5g or video.
"""

import shutil
import struct
import subprocess
import sys
import unittest
import zlib
from concurrent.futures import ThreadPoolExecutor

from firmware import BUILD_EXT, CORE, FIRMWARE, MODEL, ROOT  # noqa: F401

VIDEO_MODELS = ("ipod-video-5g", "ipod-video-5-5g")

if MODEL in VIDEO_MODELS:
    from paths import EMU, EMU_MODEL, STOCK, TESTLIB  # rainbos-video's core/paths.py
    from test_e2e import readable  # rainbos-video's core/test_e2e.py
    STOCK = STOCK[MODEL]
else:
    # Another model's suites run; these skip, and nothing here is used.
    EMU = EMU_MODEL = STOCK = TESTLIB = readable = None

# Runs going at once; a run takes a core for a minute or two.
PARALLEL = 6
RATE = 44100

# Choose English at the Language menu, which shows at about 4 s; the main menu then has Music highlighted. 1.3 keeps
# the choice in Preferences when it next saves them, which these runs end before, so every boot shows the menu.
BOOT = "wait 5s\npress select\nwait 1s\n"
# From the main menu: Settings, its fifth row.
TO_SETTINGS = "turn 21\nwait 500ms\npress select\nwait 1s\n"
# 1.3 moves Settings' highlight a row every four wheel positions. Settings' rows: About, Main Menu, Shuffle, Repeat,
# Volume Limit, Backlight Timer, Brightness, Audiobooks, EQ (8), Compilations, Sound Check (10), Clicker and on.
WHEEL_PER_ROW = 4
AFTER_EQ = 9
AFTER_SOUND_CHECK = 11
TOGGLE = "press select\nwait 1s\n"
# Back to the main menu, Music, Songs (its fourth row), and the first song, recording from the press.
TOP = "turn -40\nwait 300ms\n"
SONGS = "turn 12\nwait 300ms\npress select\nwait 1s\n"
RECORD = "record song.wav\npress select\nwait 1500ms\nrecord-stop\n"
PLAY = "press menu\nwait 1500ms\n" + TOP + "press select\nwait 1s\n" + SONGS + RECORD
# From the main menu just after boot, whose first turn can lose positions, as each list is turned to its top first.
PLAY_FROM_BOOT = TOP + "press select\nwait 1s\n" + TOP + SONGS + RECORD

# The screen: 320 by 240, nine rows of 24 pixels under a 24-pixel title. A row a turn has scrolled to shows last,
# rows 216 to 239; its value is drawn at the right, left of the scroll bar.
SCREEN = range(240)
LAST_ROW = range(216, 240)
VALUE_COLUMNS = range(220, 312)


def to_row(row):
    """From Settings' first row to `row`."""
    return f"turn {WHEEL_PER_ROW * row}\nwait 500ms\n"


def skip_unless_video():
    if MODEL not in VIDEO_MODELS:
        raise unittest.SkipTest(f"a Video suite; RAINBOS_MODEL is {MODEL}, not one of {', '.join(VIDEO_MODELS)}")
    for p in (STOCK, EMU, TESTLIB):
        if not p.exists():
            raise unittest.SkipTest(f"{p} is missing; see rainbos-video's core/test_e2e.py")


def run(*cmd):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True)
    if r.returncode != 0:
        raise AssertionError(f"{' '.join(map(str, cmd))} failed:\n{r.stdout}{r.stderr}")
    return r.stdout


def build(work, extensions):
    """Builds the core and the extensions for MODEL into work, and a firmware image with the core. Returns the
    image."""
    skip_unless_video()
    work.mkdir(parents=True, exist_ok=True)
    run(sys.executable, CORE / "build.py", "--stock", STOCK, "--out", work / "core")
    for ext in extensions:
        run(sys.executable, *BUILD_EXT, "--stock", STOCK, "--out", work, ext)
    image = work / "area.bin"
    run(sys.executable, FIRMWARE / "tools/firmware_image.py", "--stock", STOCK, "--patch",
        work / "core/rainbos-core.json", "--out", image)
    return image


def cat(work, disk, path):
    """A file from a saved disk's volume as bytes, or None."""
    copy = readable(disk, work / (disk.name + ".512"))
    try:
        r = subprocess.run([str(TESTLIB), "cat", str(copy), path], capture_output=True)
    finally:
        copy.unlink(missing_ok=True)
    return r.stdout if r.returncode == 0 else None


def clean(work):
    """Deletes the disks in work, about 300 MB each."""
    for p in work.glob("*.img*"):
        p.unlink()


def emulate(work, image, runs):
    """Boots each run, (disk, script) by name, on the image or, for a name starting "stock", Apple's firmware,
    several at once. Returns each run's log and the RainbOS/load.txt it left, as text or None."""
    def boot(name):
        disk, script = runs[name]
        (work / f"{name}.txt").write_text(script)
        out, saved = work / name, work / f"{name}.img"
        shutil.rmtree(out, ignore_errors=True)
        saved.unlink(missing_ok=True)
        out.mkdir()
        firmware = STOCK if name.startswith("stock") else image
        p = subprocess.run(
            [str(EMU), "--model", EMU_MODEL[MODEL], "--firmware", str(firmware), "--disk", str(work / disk),
             "--quiet", "--power", "battery", "--script", str(work / f"{name}.txt"), "--out", str(out),
             "--save-disk", str(saved)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        log = out / "run.log"
        load = cat(work, saved, "RainbOS/load.txt") if saved.exists() else None
        return name, p.stdout + (log.read_text() if log.exists() else ""), load and load.decode()

    with ThreadPoolExecutor(PARALLEL) as pool:
        results = list(pool.map(boot, runs))
    return {n: log for n, log, _ in results}, {n: load for n, _, load in results}


def wav_frames(path):
    """The (left, right) frames of one of rainbow-emu's 16-bit stereo WAVs."""
    data = path.read_bytes()
    at = data.index(b"data") + 8
    n = (len(data) - at) // 4
    return list(struct.iter_unpack("<hh", data[at:at + 4 * n]))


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


def tone(frames):
    """The song in a recording: its longest stretch of sound. Select's click, which 1.3 plays through the same
    output, comes before it as a short stretch of its own."""
    return max(segments(frames), key=len)


def same_start(a, b):
    """The common part of two songs, each from its first sound: a recording ends at a fixed time after the press that
    starts the song, and the song starts a few frames later or sooner as the code before it changes."""
    n = min(len(a), len(b))
    return a[:n], b[:n]


def onset(frames, channel, above=0):
    """The first frame whose channel is louder than `above`."""
    return next(i for i, f in enumerate(frames) if abs(f[channel]) > above)


def png_pixels(png):
    """The rows of one of rainbow-emu's PNGs as bytes, three a pixel for colour."""
    at, idat, width, height, channels = 8, b"", 0, 0, 1
    while at < len(png):
        (n,) = struct.unpack_from(">I", png, at)
        kind, body = png[at + 4:at + 8], png[at + 8:at + 8 + n]
        if kind == b"IHDR":
            width, height = struct.unpack_from(">II", body)
            channels = 3 if body[9] == 2 else 1
        elif kind == b"IDAT":
            idat += body
        at += 12 + n
    raw = zlib.decompress(idat)
    row = width * channels + 1
    if any(raw[y * row] for y in range(height)):
        raise ValueError("a PNG row is filtered; rainbow-emu writes them unfiltered")
    return [raw[y * row + 1:(y + 1) * row] for y in range(height)], channels


def changed_pixels(before, after):
    """The (row, column) of each pixel that differs between two screenshots."""
    (a, channels), (b, _) = png_pixels(before.read_bytes()), png_pixels(after.read_bytes())
    return {(y, x // channels) for y in range(len(a)) for x in range(len(a[y])) if a[y][x] != b[y][x]}
