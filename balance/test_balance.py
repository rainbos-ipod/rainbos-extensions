#!/usr/bin/env python3
"""End-to-end check of Balance in rainbow-emu on the iPod mini 2G, through the WM8711's headphone gain.

    RAINBOS_MODEL=ipod-mini-2g python3 balance/test_balance.py

Balance is for the mini 2G only, so with RAINBOS_MODEL unset this test sets it; with another model it skips. It
builds the mini's core (rainbos-mini, RAINBOS_MINI_FIRMWARE or beside this repository) and Balance, an area with the
core by rainbos-mini's core/area.py, and testlib disks whose songs are a 1 kHz sine at full scale (0 dBFS), 60 s
long. Each run records, through rainbow-emu's model of the codec's two headphone gains (R2 and R3), what each ear
gets, and saves the codec's register log. rainbow-emu boots with sysinfo's PolicyFlags cleared, so Apple's ceiling is
the full 256.

- stock, center: Apple's firmware, and the core with Balance at Center, play the first song at the first-boot volume.
  Center's headphone writes are stock's, write for write, and both ears get Apple's 0x58.
- steps: a song playing, Settings > Balance, and each of the 15 rows chosen in turn. After each, the ear the row names
  is that many dB below the other, which keeps Apple's 0x58, within 0.1 dB, and no write passes Apple's gain. The
  last row chosen, Left -6 dB, is saved when Menu closes the list.
- again: the steps disk booted again: the Settings row shows Left -6 dB and the song plays with the left ear 6 dB
  down. torn: one good file and one cut short: the good one's balance. damaged: both damaged: Center, and load.txt
  says so.
- ended: on a disk of 3 s songs, the last song played to its end, then Left -6 dB chosen with nothing playing, and
  the last song played again: the left ear is 6 dB down from its first write; then, after it ends, Center chosen and
  the song played once more: both ears get Apple's 0x58 again. Apple's gain is the same on each play, so the new
  balance reaches the codec only because Balance clears mode 2's cache of the last gain.
- boost: a +100% track at the top of the wheel with Right -6 dB: the left ear gets Apple's top, 0x7b, and the right
  6 dB below it.
- limit, when the firmware's sdk/apple.ld has site_codec_write and volume-limit lists the mini 2G: Volume Limit at
  70% and Balance at Right -6 dB with the +100% track at the top: neither ear passes the limit's register and the right
  is 6 dB below it.

Everything it writes goes under build/balance.
"""

import json
import math
import os
import shutil
import struct
import subprocess
import sys
import unittest
from pathlib import Path

os.environ.setdefault("RAINBOS_MODEL", "ipod-mini-2g")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from firmware import BUILD_EXT, CORE, FIRMWARE, MODEL, ROOT  # noqa: E402

MINI = MODEL == "ipod-mini-2g"
if MINI:
    import area
    from paths import EMU, EMU_MODEL, STOCK, TESTLIB
    from test_e2e import run, screen_rows

WORK = ROOT / "build/balance"
EXT = "RainbOS/ext/balance.rbx"
LIMIT_EXT = "RainbOS/ext/volume-limit.rbx"

# The rows of Settings > Balance, top to bottom, as the step in dB: below 0 the right ear down, above 0 the left.
STEPS = [-12, -9, -6, -4, -3, -2, -1, 0, 1, 2, 3, 4, 6, 9, 12]
CENTER = STEPS.index(0)
# Apple's gain for the first-boot volume, 108 (0x3e + 59 * 54 / 121), and for the top of the wheel, 127 at the codec
# driver's input. 1 dB a step, 0x79 0 dB, below 0x30 mute.
FIRST_BOOT_GAIN, TOP_GAIN, MUTE_BELOW = 0x58, 0x7B, 0x30
# A full-scale sine's RMS, in dB of full scale.
TONE_RMS_DB = 20 * math.log10(32767 / 32768 / math.sqrt(2))
TOLERANCE_DB = 0.1


def expected_db(gain):
    return TONE_RMS_DB + gain - 0x79


# Choose English, then Settings; a saved disk boots to the main menu.
BOOT = "wait 12s\npress select\nwait 1s\nturn 14\nwait 300ms\npress select\nwait 1s\n"
BOOT_SAVED = "wait 12s\nturn 14\nwait 300ms\npress select\nwait 1s\n"
SELECT = "press select\nwait 1s\n"
MENU = "press menu\nwait 1s\n"


def to_row(n):
    """The list's row n from its top: turn well past the top first, then four clicks, which the first turn after
    Menu can lose, then five a row. One long turn overshoots the lower rows of a 15-row list."""
    return "turn -80\nwait 300ms\nturn 4\nwait 300ms\n" + "turn 5\nwait 300ms\n" * n


# Settings' rows: About, Main Menu, Shuffle, Repeat, Backlight Timer, Audiobooks, EQ, Sound Check, then Balance.
BALANCE_ROW = 8
# Volume Limit goes after EQ, before Sound Check, so Balance moves down one with it.
LIMIT_ROW = 7
# From Settings, Music > Songs; the first song plays from the press.
TO_SONGS = MENU + "turn -40\nwait 300ms\npress select\nwait 1s\n" + to_row(3) + SELECT
TOP = "turn 200\nwait 1s\n"
# From Now Playing back to the main menu and into Settings.
TO_SETTINGS = MENU * 3 + to_row(2) + SELECT


# From any screen with nothing playing, back to the main menu and into Settings.
IDLE_TO_SETTINGS = MENU * 4 + to_row(2) + SELECT
# From Settings, a balance chosen in Settings > Balance; Menu goes back to Settings and saves.
def choose(step):
    return to_row(BALANCE_ROW) + SELECT + to_row(STEPS.index(step)) + "press select\nwait 500ms\n" + MENU


# The last of 5 songs of 3 s played to its end, recorded; when the play list ends nothing plays.
LAST_SONG = 4
def play_last(name):
    return (TO_SONGS + to_row(LAST_SONG) + f"record {name}.wav {name}-hp.wav\npress select\nwait 2500ms\n"
            "record-stop\nwait 3s\n")


ENDED = (BOOT + play_last("first") + IDLE_TO_SETTINGS + choose(6) + play_last("left6") + IDLE_TO_SETTINGS
         + choose(0) + play_last("center") + "codec-log codec.txt\n")

# The first song at the first-boot volume, recorded, then the codec log.
PLAY = TO_SONGS + "record song.wav song-hp.wav\npress select\nwait 3s\nrecord-stop\ncodec-log codec.txt\n"
# The same with the wheel at the top.
PLAY_TOP = (TO_SONGS + "press select\nwait 1s\n" + TOP + "record song.wav song-hp.wav\nwait 1500ms\nrecord-stop\n"
            "codec-log codec.txt\n")
# Each row chosen in turn with the song playing, each recorded; the last, Left -6 dB, stays.
STEPS_SCRIPT = (BOOT + TO_SONGS + "press select\nwait 2s\n" + TO_SETTINGS + to_row(BALANCE_ROW) + SELECT
                + "".join(to_row(i) + f"press select\nwait 700ms\nrecord step{i}.wav step{i}-hp.wav\nwait 500ms\n"
                          "record-stop\n" for i in range(len(STEPS)))
                + to_row(STEPS.index(6)) + "press select\nwait 500ms\nscreenshot list.png\n" + MENU
                + "screenshot settings.png\ncodec-log codec.txt\n")

# The balance's files: a magic word, a generation and its complement, the step and its complement.
MAGIC = 0x314C4252
# The mini's screen is 110 rows; the title bar is the top 20.
BELOW_TITLE = range(20, 110)
FILES = ("RainbOS/balance0.set", "RainbOS/balance1.set")


def balance_file(generation, step):
    return struct.pack("<5I", MAGIC, generation, ~generation & 0xFFFFFFFF, step & 0xFFFFFFFF, ~step & 0xFFFFFFFF)


def has_volume_limit():
    sdk = (FIRMWARE / "sdk/apple.ld").read_text()
    manifest = json.loads((ROOT / "volume-limit/extension.json").read_text())
    return "site_codec_write" in sdk and MODEL in manifest["models"]


def build():
    if not MINI:
        raise unittest.SkipTest(f"Balance is for the mini 2G only; RAINBOS_MODEL is {MODEL}")
    for p in (STOCK, EMU, TESTLIB):
        if not p.exists():
            raise unittest.SkipTest(f"{p} is missing; see rainbos-mini's core/test_e2e.py")
    WORK.mkdir(parents=True, exist_ok=True)
    run(sys.executable, CORE / "build.py", "--stock", STOCK, "--out", WORK / "core")
    out = WORK / "area.bin"
    out.write_bytes(area.from_files(STOCK, WORK / "core/rainbos-core.json"))
    run(sys.executable, *BUILD_EXT, "--stock", STOCK, "--out", WORK, HERE)
    ext = ("--add", f"{EXT}={WORK / 'balance.rbx'}")
    tone = ("--tracks", 5, "--tone", 1000, "--full-scale", "--seconds", 60)
    disks = {"plain": (), "bal": ext}
    run(TESTLIB, "--tracks", 5, "--tone", 1000, "--full-scale", "--seconds", 3, *ext, "--out", WORK / "short.img")
    files = {"torn": (balance_file(1, 4), balance_file(2, -9)[:12]),
             "damaged": (balance_file(3, 4)[:16] + b"\0\0\0\0", b"RBL1" + bytes(16)),
             "right6": (balance_file(1, -6),)}
    for name, contents in files.items():
        adds = list(ext)
        for path, data in zip(FILES, contents):
            (WORK / f"{name}-{path[-5]}.set").write_bytes(data)
            adds += ["--add", f"{path}={WORK / f'{name}-{path[-5]}.set'}"]
        disks[f"{name}-disk"] = tuple(adds)
    disks["boost-right6"] = disks.pop("right6-disk") + ("--volume", 100)
    if has_volume_limit():
        run(sys.executable, *BUILD_EXT, "--stock", STOCK, "--out", WORK, ROOT / "volume-limit")
        disks["limit-disk"] = disks["boost-right6"] + ("--add", f"{LIMIT_EXT}={WORK / 'volume-limit.rbx'}")
    for name, extra in disks.items():
        run(TESTLIB, *tone, *extra, "--out", WORK / f"{name}.img")
    return out


def emulate(area_bin, runs, at_once=4):
    """Boots each run, (disk, script) by name, on the area or, for names starting stock, Apple's firmware, a few at a
    time. Returns each run's log and the load.txt it left."""
    logs, loads, names = {}, {}, list(runs)
    for i in range(0, len(names), at_once):
        procs = {}
        for name in names[i:i + at_once]:
            disk, script = runs[name]
            (WORK / f"{name}.txt").write_text(script)
            out = WORK / name
            shutil.rmtree(out, ignore_errors=True)
            (WORK / f"{name}.img").unlink(missing_ok=True)
            out.mkdir()
            firmware = STOCK if name.startswith("stock") else area_bin
            procs[name] = subprocess.Popen(
                [str(EMU), *EMU_MODEL, "--firmware", str(firmware), "--disk", str(WORK / disk), "--quiet",
                 "--power", "battery", "--policy-flags", "0", "--script", str(WORK / f"{name}.txt"),
                 "--out", str(out), "--save-disk", str(WORK / f"{name}.img")],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for name, p in procs.items():
            output = p.communicate()[0]
            log = WORK / name / "run.log"
            logs[name] = output + (log.read_text() if log.exists() else "")
            r = subprocess.run([str(TESTLIB), "cat", str(WORK / f"{name}.img"), "RainbOS/load.txt"],
                               capture_output=True, text=True)
            loads[name] = r.stdout if r.returncode == 0 else ""
    return logs, loads


def headphones(path, seconds):
    """The left and right channels' RMS in dB over the end of one of rainbow-emu's headphone recordings, 32-bit
    float."""
    data = Path(path).read_bytes()
    at = data.index(b"data") + 8
    samples = struct.unpack(f"<{(len(data) - at) // 4}f", data[at:])[-2 * int(44100 * seconds):]

    def rms_db(xs):
        return 20 * math.log10(math.sqrt(sum(x * x for x in xs) / len(xs)))

    return rms_db(samples[0::2]), rms_db(samples[1::2])


def gain_writes(log):
    """The codec log's writes to the headphone gain: (register, value)."""
    out = []
    for line in log.splitlines():
        _, reg, value = line.split()
        if reg in ("R02", "R03"):
            out.append((reg, int(value, 16)))
    return out


def ears(writes):
    """Each ear's gain after a list of WM8711 headphone writes, as the codec keeps them: R2 sets the left, R3 the
    right, and bit 8 both."""
    left = right = None
    for reg, value in writes:
        if reg == "R02" or value & 0x100:
            left = value & 0x7F
        if reg == "R03" or value & 0x100:
            right = value & 0x7F
    return left, right


def split(step, gain):
    """The left and right gains Balance gives a step at Apple's gain."""
    down = max(gain - abs(step), MUTE_BELOW)
    return (gain, down) if step < 0 else (down, gain) if step > 0 else (gain, gain)


class BalanceInEmulator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        area_bin = build()
        cls.runs = {
            "stock": ("plain.img", BOOT + PLAY),
            "center": ("bal.img", BOOT + PLAY),
            "steps": ("bal.img", STEPS_SCRIPT),
            "torn": ("torn-disk.img", BOOT + PLAY),
            "damaged": ("damaged-disk.img", BOOT + PLAY),
            "boost": ("boost-right6.img", BOOT + PLAY_TOP),
            "ended": ("short.img", ENDED),
        }
        if has_volume_limit():
            cls.runs["limit"] = ("limit-disk.img", BOOT + to_row(LIMIT_ROW) + SELECT + to_row(6)
                                 + "press select\nwait 500ms\n" + MENU + PLAY_TOP)
        cls.logs, cls.loads = emulate(area_bin, cls.runs)
        logs, loads = emulate(area_bin, {"again": ("steps.img", BOOT_SAVED + to_row(BALANCE_ROW)
                                                   + "screenshot settings.png\n" + PLAY)})
        cls.logs.update(logs)
        cls.loads.update(loads)

    def codec(self, name):
        return gain_writes((WORK / name / "codec.txt").read_text())

    def assert_ears(self, name, file, left, right, seconds=0.4):
        got = headphones(WORK / name / file, seconds)
        for ear, g, want in zip(("left", "right"), got, (left, right)):
            self.assertAlmostEqual(g, expected_db(want), delta=TOLERANCE_DB, msg=f"{name} {file} {ear}")

    def file(self, name, path):
        r = subprocess.run([str(TESTLIB), "cat", str(WORK / f"{name}.img"), path], capture_output=True)
        return r.stdout if r.returncode == 0 else None

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_it_loads_with_its_hook(self):
        load = self.loads["center"]
        self.assertIn("hook balance_hp_left at 0x1464f8", load)
        self.assertIn("balance: Balance after Sound Check, Center", load)

    def test_center_writes_the_codec_as_stock_does(self):
        self.assertEqual(self.codec("center"), self.codec("stock"))
        self.assertEqual(ears(self.codec("stock")), (FIRST_BOOT_GAIN, FIRST_BOOT_GAIN))
        for name in ("stock", "center"):
            self.assert_ears(name, "song-hp.wav", FIRST_BOOT_GAIN, FIRST_BOOT_GAIN)

    def test_each_step_sets_each_ear(self):
        for i, step in enumerate(STEPS):
            with self.subTest(step=step):
                self.assert_ears("steps", f"step{i}-hp.wav", *split(step, FIRST_BOOT_GAIN))

    def test_no_write_passes_apples_gain(self):
        writes = self.codec("steps")
        self.assertTrue(any(reg == "R03" for reg, _ in writes))
        self.assertTrue(all(v & 0x7F <= FIRST_BOOT_GAIN for _, v in writes), writes)
        self.assertEqual(ears(writes), split(6, FIRST_BOOT_GAIN))

    def test_the_balance_survives_a_restart(self):
        self.assertEqual(self.file("steps", FILES[0]), balance_file(1, 6))
        self.assertIsNone(self.file("steps", FILES[1]))
        self.assertIn("balance: Balance after Sound Check, Left -6 dB", self.loads["again"])
        self.assertEqual(ears(self.codec("again")), split(6, FIRST_BOOT_GAIN))
        self.assert_ears("again", "song-hp.wav", *split(6, FIRST_BOOT_GAIN))
        # The same Settings screen below the title bar, whose play icon only the steps run shows.
        self.assertEqual(screen_rows((WORK / "again/settings.png").read_bytes(), BELOW_TITLE),
                         screen_rows((WORK / "steps/settings.png").read_bytes(), BELOW_TITLE))

    def test_a_torn_write_keeps_the_previous_balance(self):
        self.assertIn("Balance after Sound Check, Left -4 dB", self.loads["torn"])
        self.assert_ears("torn", "song-hp.wav", *split(4, FIRST_BOOT_GAIN))

    def test_two_damaged_files_give_center(self):
        self.assertIn("hold no good copy; Balance at Center", self.loads["damaged"])
        self.assert_ears("damaged", "song-hp.wav", FIRST_BOOT_GAIN, FIRST_BOOT_GAIN)

    def test_a_balance_chosen_between_songs_reaches_the_next(self):
        self.assert_ears("ended", "first-hp.wav", FIRST_BOOT_GAIN, FIRST_BOOT_GAIN, seconds=1)
        self.assert_ears("ended", "left6-hp.wav", *split(6, FIRST_BOOT_GAIN), seconds=1)
        self.assert_ears("ended", "center-hp.wav", FIRST_BOOT_GAIN, FIRST_BOOT_GAIN, seconds=1)
        writes = self.codec("ended")
        self.assertTrue(all(v & 0x7F <= FIRST_BOOT_GAIN for _, v in writes), writes)
        self.assertEqual(ears(writes), (FIRST_BOOT_GAIN, FIRST_BOOT_GAIN))

    def test_a_boosted_track_at_the_top(self):
        self.assertEqual(ears(self.codec("boost")), split(-6, TOP_GAIN))
        self.assert_ears("boost", "song-hp.wav", *split(-6, TOP_GAIN))

    def test_with_volume_limit_neither_ear_passes_the_limit(self):
        if "limit" not in self.runs:
            self.skipTest("Volume Limit is not built for the mini 2G in this firmware and checkout")
        cap = 0x3E + 59 * (70 * 256 // 100 // 2) // 121
        self.assertIn("hook codec_write at", self.loads["limit"])
        # Volume Limit's file, saved as its list closed: its percent, 70, at byte 12.
        self.assertEqual(struct.unpack_from("<I", self.file("limit", "RainbOS/vollim0.set"), 12)[0], 70)
        writes = self.codec("limit")
        self.assertTrue(all(v & 0x7F <= cap for _, v in writes), writes)
        self.assertEqual(ears(writes), split(-6, cap))
        self.assert_ears("limit", "song-hp.wav", *split(-6, cap))


if __name__ == "__main__":
    unittest.main()
