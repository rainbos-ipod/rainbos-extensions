#!/usr/bin/env python3
"""End-to-end check of Volume Limit in rainbow-emu, through the WM8975's headphone gain.

    python3 volume-limit/test_volume_limit.py

Builds the core, Volume Limit and Custom EQ and a firmware area with the core, and testlib disks whose songs are a
1 kHz sine at full scale (0 dBFS), 20 s long: plain ones, ones with every track's volume adjustment at +100% and at
-50%, and ones holding the limit's two files already written, one whole and one torn, or both damaged. Then it
boots them in rainbow-emu a few at a time. Each run records what the I2S output plays and, through rainbow-emu's
model of the codec's headphone gain (registers 2 and 3), what the headphones get, and saves the codec's register
log. Unless a run's name starts eu-, rainbow-emu boots with sysinfo's PolicyFlags cleared, as most players have
them; left as it is, the emulator boots as an EU player, whose ceiling Apple sets 10 dB lower.

- stock, none, off: Apple's firmware, the core alone and the core with Volume Limit at Off, each playing the first
  song with the wheel turned to the top. The I2S output is the same in all three, and the headphones get Apple's
  full volume, register 0x7b. stock-still, off-still: the same with the wheel left alone, a pause, play and the
  next track; Off's codec log is stock's write for write.
- lim-90, lim-70, lim-50: the limit chosen in Settings > Volume Limit, then the same. The headphones get the limit's
  register, within 0.5 dB of its level, and the codec log never passes it. lim-70 also checks the screens, the
  Settings row's value and the file it saves.
- boost-off, boost-70: a track at +100%. Without the limit it passes Apple's ceiling; with it, neither at the
  first-boot volume nor at the top does it pass the limit. cut-70: a track at -50% plays quieter than the limit,
  at Apple's arithmetic for the lowered ceiling.
- live: a +100% track playing at the top with Off, then 70% chosen while it plays, then Off again. The lower
  limit reaches the codec within a slot of the press, though the level Apple sends it does not change; the higher
  one writes nothing until the wheel moves.
- again: the disk lim-70 saved, booted again: 70%, and a change saved to the other file. torn: one good file and
  one torn: the good one's limit. damaged: both damaged: Off, and load.txt says so.
- reset: 70% chosen, then Settings > Reset All Settings > Reset and English again. Settings shows Off, both files
  hold Off and the headphones get Apple's full volume at the top; reset-again, its disk booted again, stays Off.
  cancel: the same with Cancel, which keeps 70%; cancel-again, its disk booted again, keeps it. stock-reset: Apple's
  firmware reset the same way, whose language list the reset run's matches.
- usb-reset, fw-reset: a disk holding 70% in its first file, booted on USB and on FireWire power, then reset the
  same way. Settings shows Off and both files hold Off, as on battery (ticket 0267); again-usb-reset and
  again-fw-reset, their disks booted again on battery, stay Off. computer: the same disk plugged into a computer,
  the presses for a reset made while Apple shows "Do not disconnect", then unplugged: the files keep 70%.
- eu-off, eu-90, eu-70: as an EU player. The limits below Apple's ceiling apply; 90%, above it, leaves Apple's.
- flat-, rnb-, custom-: Flat (EQ off), R & B and Custom EQ, with the limit at 50% and without the extension. The
  I2S output is the same: the limit changes no sample.

Needs what core/test_e2e.py needs, found the same way by core/paths.py, a rainbow-emu with the headphone recording,
the codec log and --policy-flags (headphone-gain-0208 or later), and a testlib with --full-scale and --volume.
Everything it writes goes under build/volume-limit.

RAINBOS_MODEL=ipod-mini-2g runs it on the mini 2G (firmware.py, emu_model.py), through the WM8711's headphone gain.
Apple's 1.4.1 writes the left register alone with LRHPBOTH set, so each change of volume is one write where the 4G
mono's is two, and an input of 0 is register 0x2f, mute, where the 4G mono's is 0. It needs the firmware's
core/test_eq.py, which rainbos-mini has from ticket 0229.
RAINBOS_MODEL=ipod-4g-color runs it on the 4G Color's RetailOS 1.2.1, whose WM8975 driver is the 4G mono's, with the
Color's own screens. It needs the Color core's lists (ticket 0237).
"""

import hashlib
import math
import shutil
import struct
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from firmware import BUILD_EXT, ROOT  # noqa: E402
from paths import EMU, STOCK, TESTLIB  # noqa: E402
from test_e2e import png_pixels, run, screen_rows  # noqa: E402
from test_eq import PRESETS, frames  # noqa: E402
from emu_model import COLOR, EMU_ARGS, FOUR_G, NEEDS, SCREEN, build_area  # noqa: E402

# The 4G mono and the 4G Color drive a WM8975 alike (the Color's 0x1af130 is 3.1.1's 0x160478); the mini a WM8711.
WM8975 = FOUR_G or COLOR

WORK = ROOT / "build/volume-limit"
EXT = "RainbOS/ext/volume-limit.rbx"
CUSTOM_EXT = "RainbOS/ext/custom-eq.rbx"

# The design, from README.md: a limit is a percent of the volume bar, its level that part of Apple's 256, and its
# register what Apple's 0x14fae0 makes of the level, 0x3e + 59 * (level / 2) / 121.
LIMITS = [None, 95, 90, 85, 80, 75, 70, 65, 60, 55, 50]


def level(percent):
    return percent * 256 // 100


# The register Apple writes for an input of 0: 0 on the 4G mono, 0x2f on the mini, both mute.
MUTE = 0 if WM8975 else 0x2F
# The headphone gain writes for one change of volume: left and right on the 4G mono, the left with LRHPBOTH on the
# mini.
WRITES_PER_CHANGE = 2 if WM8975 else 1


def register(lvl):
    """The headphone gain register Apple writes for a level, with no trim: its 0x43dd0 and 0x14fae0, the mini's
    0x43580 and 0x146440."""
    v = min(lvl // 2, 127)
    return 0x3E + 59 * v // 121 if v else MUTE


def adjusted(lvl, percent):
    """A level after a track's volume adjustment, as 0x43dd0 applies it, in 0 to 512. testlib writes the percent
    as iTunes does, of 255 rounded half away from 0."""
    units = int(math.copysign((abs(percent) * 2550 // 100 + 5) // 10, percent))
    return max(0, min(512, int(lvl * abs(1 + units / 255))))


# Apple's full volume on most players and its EU ceiling, and the first-boot volume.
FULL, EU, FIRST_BOOT = 256, 216, 108
# A full-scale sine's RMS, in dB of full scale; a register's gain is 1 dB a step from 0x79.
TONE_RMS_DB = 20 * math.log10(32767 / 32768 / math.sqrt(2))
TOLERANCE_DB = 0.5


def expected_db(reg):
    return TONE_RMS_DB + reg - 0x79


# Choose English, then Settings: the main menu's third row, or its fourth after Photos on the 4G Color, which takes
# 2 s longer to its language screen.
SETTINGS_ROW = 3 if COLOR else 2
BOOT = (("wait 12s\n" if COLOR else "wait 10s\n") + "press select\nwait 1s\n" + f"turn {5 * SETTINGS_ROW + 4}\n"
        + "wait 300ms\npress select\nwait 1s\n")
# A disk a run saved holds Apple's Preferences with English chosen, so it boots to the main menu.
BOOT_SAVED = BOOT.replace("press select\nwait 1s\nturn", "wait 1100ms\nturn", 1)
SELECT = "press select\nwait 1s\n"
MENU = "press menu\nwait 1s\n"


def to_row(n):
    """The list's row n from its top: the first turn after Menu can lose up to four positions, so turn well past
    the top first and then four more than the rows need."""
    return f"turn -80\nwait 300ms\nturn {5 * n + 4}\nwait 500ms\n"


# Settings rows: EQ is the sixth, and Volume Limit, after it, the seventh.
EQ_ROW, LIMIT_ROW = 6, 7
# From Settings, the limit's list, and a limit chosen there; Menu goes back to Settings and saves.
def choose_limit(percent, shots=False):
    row = LIMITS.index(percent)
    return (to_row(LIMIT_ROW) + ("screenshot settings.png\n" if shots else "") + SELECT
            + ("screenshot list.png\n" if shots else "") + to_row(row) + "press select\nwait 500ms\n"
            + ("screenshot chosen.png\n" if shots else "") + MENU + ("screenshot after.png\n" if shots else ""))


# From Settings, an EQ preset by its row in Settings > EQ: 0 Off, then PRESETS, with Custom between Classical and
# Dance when Custom EQ is there.
def choose_eq(row):
    return to_row(EQ_ROW) + SELECT + to_row(row) + SELECT + MENU


RNB_ROW = PRESETS.index("R & B") + 1
CUSTOM_ROW = PRESETS.index("Dance") + 1
# Custom EQ's list, after EQ before Volume Limit when it loads first: its 1 kHz band, the third, down 3 dB with
# eight presses (up in 3 dB steps from +12 round to -12).
CUSTOM_SETTING = to_row(EQ_ROW + 1) + SELECT + to_row(2) + "press select\nwait 300ms\n" * 8 + MENU

# From Settings, back to the main menu, Music and Songs. Then the first song, recorded from the press: 2.5 s at
# the first-boot volume, then the wheel turned to the top, and 2 s more; then a pause, play again and the next
# track, and the codec log.
TO_SONGS = MENU + "turn -40\nwait 300ms\npress select\nwait 1s\n" + to_row(3) + SELECT
TOP = "turn 200\nwait 1s\n"
PLAY = (TO_SONGS + "record song.wav song-hp.wav\npress select\nwait 2500ms\n" + TOP + "wait 2s\nrecord-stop\n"
        "press play\nwait 1s\npress play\nwait 1s\npress next\nwait 1500ms\ncodec-log codec.txt\n")
# The same without the wheel. While the wheel turns, how many of Apple's steps reach the codec depends on timing,
# which any extension shifts, so the codec logs are compared write for write on this one.
STILL = PLAY.replace(TOP, "")
# From Now Playing back to the main menu and into Settings.
TO_SETTINGS = MENU * 3 + to_row(SETTINGS_ROW) + SELECT

# From Settings, Reset All Settings, the last row, then Cancel or Reset on Apple's question. Reset leaves Apple on
# its language list; English, the first row, goes on to the main menu with Music highlighted.
RESET_ROW = 15
RESET = (to_row(RESET_ROW) + SELECT + to_row(1) + "press select\nwait 3s\nscreenshot language.png\n" + SELECT
         + to_row(SETTINGS_ROW) + SELECT)
CANCEL = to_row(RESET_ROW) + SELECT + to_row(0) + SELECT

# Live: a +100% track playing at the top; then 70% chosen while it plays, then Off.
LIVE = (BOOT + TO_SONGS + "press select\nwait 1500ms\n" + TOP + "record before.wav before-hp.wav\nwait 1s\n"
        "record-stop\n" + TO_SETTINGS + to_row(LIMIT_ROW) + SELECT + to_row(LIMITS.index(70))
        + "log choose 70\npress select\nwait 1500ms\nrecord after.wav after-hp.wav\nwait 1s\nrecord-stop\n"
        + to_row(0) + "log choose off\npress select\nwait 1500ms\nrecord raised.wav raised-hp.wav\nwait 1s\n"
        "record-stop\ncodec-log codec.txt\n")

# The limit's files: a magic word, a generation and its complement, the percent and its complement.
MAGIC = 0x314C5652
FILES = ("RainbOS/vollim0.set", "RainbOS/vollim1.set")


def limit_file(generation, percent):
    return struct.pack("<5I", MAGIC, generation, ~generation & 0xFFFFFFFF, percent, ~percent & 0xFFFFFFFF)


# SHA-256 of the screens, recorded from runs whose screenshots were checked by eye: Settings from Shuffle to Volume
# Limit, Volume Limit highlighted, showing Off; the list from Off to 75%, Off highlighted and marked; the list from
# 95% to 70%, 70% highlighted and marked; and Settings again, the row showing 70%.
# The mini's show five rows: Settings from Repeat to Volume Limit, the list from Off to 80% and from 90% to 70%. Its
# title is cut to "Volume Li…" on the 138-pixel row, as Apple cuts any long title.
if COLOR:
    SETTINGS_SCREEN = "17fdcc959be3cacaba33763f33e42a6c9945f9d476d306ddb11673ff8569a2a7"
    LIST_SCREEN = "f54cc3e902c8d38770a747e76faabddca95541b4976bfc4421ef11b863bc746c"
    CHOSEN_SCREEN = "9e0440eab7671ba55e263041c6ca3e68e6817b1da6c8d83ae755936d637d3b62"
    AFTER_SCREEN = "819cba8ce70e9cd092e4fedb41a43ddc320db52ce635baba0258a1a5146235a7"
elif FOUR_G:
    SETTINGS_SCREEN = "3700b4fab2af90a8758cd210288b1ad7beb5b43ad1672d23d9ef19aa6aad8dcf"
    LIST_SCREEN = "d8b73548a724090719acf9449b8b2b99ef5b55b264bbc571da3f519d41d0e5f9"
    CHOSEN_SCREEN = "4f42c83b8f0558779e1d5c6d55977cc042a6e1af50bbbf70267c91747978fdf9"
    AFTER_SCREEN = "ffc4b69d5e6d84e69c2113a7a65d5dce719292270b73801a738e6e7921568826"
else:
    SETTINGS_SCREEN = "842e8dc17087fafc8545f932fa2f57e37ba6ca9fbb707f36ca5e84aaabd3bd39"
    LIST_SCREEN = "29a960660387b6705163b22b65b6fd30c0b21e5a8d7ce8a1ef4d05e150d61916"
    CHOSEN_SCREEN = "0099a544013d16fb6478c23d38a0c4fa84c8dbafc1393a216cec1433bf79e1ae"
    AFTER_SCREEN = "99cefe12487cfe14eaba0ca6a4967d52c2c37c30b4b98d4e7759640d9b24409d"


def build():
    for p in NEEDS:
        if not p.exists():
            raise unittest.SkipTest(f"{p} is missing; see core/test_e2e.py")
    WORK.mkdir(parents=True, exist_ok=True)
    for ext in (HERE, HERE.parent / "custom-eq"):
        run(sys.executable, *BUILD_EXT, "--stock", STOCK, "--out", WORK, ext)
    area = build_area(WORK)
    tone = ("--tracks", 5, "--tone", 1000, "--full-scale", "--seconds", 20)
    limit = ("--add", f"{EXT}={WORK / 'volume-limit.rbx'}")
    custom = ("--add", f"{CUSTOM_EXT}={WORK / 'custom-eq.rbx'}")
    for name, extra in {"plain": (), "vl": limit, "boost": limit + ("--volume", 100),
                        "cut": limit + ("--volume", -50), "custom": custom, "custom-vl": custom + limit}.items():
        run(TESTLIB, *tone, *extra, "--out", WORK / f"{name}.img")
    run(TESTLIB, "--tracks", 5, "--tone", 1000, "--full-scale", "--seconds", 30, *limit, "--volume", 100,
        "--out", WORK / "long-boost.img")
    files = {"torn": (limit_file(1, 70), limit_file(2, 50)[:12]),
             "damaged": (limit_file(3, 70)[:16] + b"\0\0\0\0", b"RVL1" + bytes(16)),
             "saved-70": (limit_file(1, 70),)}
    for name, contents in files.items():
        adds = []
        for path, data in zip(FILES, contents):
            (WORK / f"{name}-{path[-5]}.set").write_bytes(data)
            adds += ["--add", f"{path}={WORK / f'{name}-{path[-5]}.set'}"]
        run(TESTLIB, *tone, *limit, *adds, "--out", WORK / f"{name}-disk.img")
    return area


def emulate(area, runs, at_once=4):
    """Boots each run, (disk, script) by name, on the area or, for names starting stock, Apple's firmware, a few at a time. Runs
    whose names start eu- boot as an EU player, and those starting usb- or fw- on USB or FireWire power. Returns
    each run's log and the load.txt it left."""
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
            firmware = STOCK if name.startswith("stock") else area
            policy = [] if name.startswith("eu-") else ["--policy-flags", "0"]
            power = {"usb": "usb", "fw": "firewire"}.get(name.split("-")[0], "battery")
            procs[name] = subprocess.Popen(
                [str(EMU), "--firmware", str(firmware), "--disk", str(WORK / disk), *EMU_ARGS,
                 "--quiet", "--power", power, *policy, "--script", str(WORK / f"{name}.txt"), "--out", str(out),
                 "--save-disk", str(WORK / f"{name}.img")],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for name, p in procs.items():
            output = p.communicate()[0]
            log = WORK / name / "run.log"
            logs[name] = output + (log.read_text() if log.exists() else "")
            r = subprocess.run([str(TESTLIB), "cat", str(WORK / f"{name}.img"), "RainbOS/load.txt"],
                               capture_output=True, text=True)
            loads[name] = r.stdout if r.returncode == 0 else ""
    return logs, loads


def headphone(path):
    """The left channel of one of rainbow-emu's headphone recordings, 32-bit float."""
    data = Path(path).read_bytes()
    at = data.index(b"data") + 8
    return struct.unpack(f"<{(len(data) - at) // 4}f", data[at:])[0::2]


def rms_db(samples):
    return 20 * math.log10(math.sqrt(sum(x * x for x in samples) / len(samples)))


def gain_writes(log):
    """The codec log's writes to the headphone gain: (time in us, register, value). On the mini, without the write
    of 0x180, gain 0, that sets the codec up at start-up, before Apple sets any volume."""
    out = []
    for line in log.splitlines():
        us, reg, value = line.split()
        if reg in ("R02", "R03") and (WM8975 or int(value, 16) & 0x7F):
            out.append((int(us), reg, int(value, 16)))
    return out


class VolumeLimitInEmulator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        area = build()
        play = BOOT + PLAY
        cls.runs = {
            "stock": ("plain.img", play),
            "stock-still": ("plain.img", BOOT + STILL),
            "off-still": ("vl.img", BOOT + STILL),
            "none": ("plain.img", play),
            "off": ("vl.img", play),
            "lim-90": ("vl.img", BOOT + choose_limit(90) + PLAY),
            "lim-70": ("vl.img", BOOT + choose_limit(70, shots=True) + PLAY),
            "lim-50": ("vl.img", BOOT + choose_limit(50) + PLAY),
            "boost-off": ("boost.img", play),
            "boost-70": ("boost.img", BOOT + choose_limit(70) + PLAY),
            "cut-70": ("cut.img", BOOT + choose_limit(70) + PLAY),
            "live": ("long-boost.img", LIVE),
            "torn": ("torn-disk.img", play),
            "damaged": ("damaged-disk.img", play),
            "eu-off": ("vl.img", play),
            "eu-90": ("vl.img", BOOT + choose_limit(90) + PLAY),
            "eu-70": ("vl.img", BOOT + choose_limit(70) + PLAY),
            "flat-50": ("vl.img", BOOT + choose_limit(50) + PLAY),
            "rnb-none": ("plain.img", BOOT + choose_eq(RNB_ROW) + PLAY),
            "rnb-50": ("vl.img", BOOT + choose_limit(50) + choose_eq(RNB_ROW) + PLAY),
            "custom-none": ("custom.img", BOOT + CUSTOM_SETTING + choose_eq(CUSTOM_ROW) + PLAY),
            "custom-50": ("custom-vl.img", BOOT + CUSTOM_SETTING + choose_limit(50).replace(
                to_row(LIMIT_ROW), to_row(LIMIT_ROW + 1), 1) + choose_eq(CUSTOM_ROW) + PLAY),
            "reset": ("vl.img", BOOT + choose_limit(70) + RESET + to_row(LIMIT_ROW) + "screenshot settings.png\n"
                      + PLAY),
            "cancel": ("vl.img", BOOT + choose_limit(70) + CANCEL + PLAY),
            # Stock's Settings has no Volume Limit; the turn to its row 15 stops at its last, Reset All Settings.
            "stock-reset": ("plain.img", BOOT + RESET),
            "usb-reset": ("saved-70-disk.img", BOOT + RESET + to_row(LIMIT_ROW) + "screenshot settings.png\n"),
            "fw-reset": ("saved-70-disk.img", BOOT + RESET + to_row(LIMIT_ROW) + "screenshot settings.png\n"),
            "computer": ("saved-70-disk.img", BOOT + "usb plug\nwait 5s\nscreenshot plugged.png\n" + RESET
                         + "usb unplug\nwait 3s\n"),
        }
        cls.logs, cls.loads = emulate(area, cls.runs)
        again = (BOOT_SAVED + to_row(LIMIT_ROW) + "screenshot settings.png\n" + PLAY + TO_SETTINGS
                 + choose_limit(50) + "wait 1s\n")
        logs, loads = emulate(area, {"again": ("lim-70.img", again), "reset-again": ("reset.img", BOOT_SAVED + PLAY),
                                     "cancel-again": ("cancel.img", BOOT_SAVED + PLAY),
                                     "again-usb-reset": ("usb-reset.img", BOOT_SAVED + PLAY),
                                     "again-fw-reset": ("fw-reset.img", BOOT_SAVED + PLAY)})
        cls.logs.update(logs)
        cls.loads.update(loads)

    def codec(self, name):
        return (WORK / name / "codec.txt").read_text()

    def level_db(self, name, file="song-hp.wav", seconds=1.5):
        """The headphone level over the end of a recording."""
        return rms_db(headphone(WORK / name / file)[-int(44100 * seconds):])

    def first_boot_db(self, name):
        """The headphone level over a second of the song from 0.3 s in, before the wheel turns."""
        hp = headphone(WORK / name / "song-hp.wav")
        start = next(i for i, x in enumerate(hp) if x)
        return rms_db(hp[start + 13230:start + 57330])

    def file(self, name, path):
        r = subprocess.run([str(TESTLIB), "cat", str(WORK / f"{name}.img"), path], capture_output=True)
        return r.stdout if r.returncode == 0 else None

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_off_writes_the_codec_as_stock_does(self):
        stock = [line.split()[1:] for line in self.codec("stock-still").splitlines()]
        self.assertEqual([line.split()[1:] for line in self.codec("off-still").splitlines()], stock)
        self.assertGreaterEqual(len(gain_writes(self.codec("stock-still"))), WRITES_PER_CHANGE)
        for name in ("stock", "none", "off"):
            with self.subTest(name):
                writes = gain_writes(self.codec(name))
                self.assertEqual(max(v & 0x7F for _, _, v in writes), register(FULL))
                self.assertEqual(writes[-1][2] & 0x7F, register(FULL))
        self.assertIn("volume-limit: Volume Limit after EQ, Off", self.loads["off"])

    def test_a_full_scale_tone_at_the_top_plays_at_the_limits_level(self):
        for name, percent in (("off", None), ("lim-90", 90), ("lim-70", 70), ("lim-50", 50)):
            with self.subTest(name):
                reg = register(level(percent) if percent else FULL)
                self.assertEqual(gain_writes(self.codec(name))[-1][2] & 0x7F, reg)
                self.assertTrue(all(v & 0x7F <= reg for _, _, v in gain_writes(self.codec(name))))
                self.assertAlmostEqual(self.level_db(name), expected_db(reg), delta=TOLERANCE_DB)
        self.assertEqual([register(level(p)) for p in LIMITS[1:]],
                         [0x79, 0x76, 0x72, 0x6F, 0x6C, 0x69, 0x66, 0x63, 0x60, 0x5D])

    def test_a_boosted_track_never_passes_the_limit(self):
        cap = register(level(70))
        # Without the limit, +100% takes the first-boot volume up 14 dB and the top past Apple's ceiling.
        self.assertEqual(gain_writes(self.codec("boost-off"))[0][2] & 0x7F, register(adjusted(FIRST_BOOT, 100)))
        self.assertEqual(gain_writes(self.codec("boost-off"))[-1][2] & 0x7F, register(adjusted(FULL, 100)))
        self.assertGreater(register(adjusted(FIRST_BOOT, 100)), cap)
        writes = gain_writes(self.codec("boost-70"))
        self.assertTrue(writes)
        self.assertTrue(all(v & 0x7F <= cap for _, _, v in writes))
        self.assertEqual(writes[0][2] & 0x7F, cap)
        self.assertAlmostEqual(self.first_boot_db("boost-70"), expected_db(cap), delta=TOLERANCE_DB)
        self.assertAlmostEqual(self.first_boot_db("boost-off"), expected_db(register(adjusted(FIRST_BOOT, 100))),
                               delta=TOLERANCE_DB)
        self.assertAlmostEqual(self.level_db("boost-70"), expected_db(cap), delta=TOLERANCE_DB)

    def test_a_quieter_track_stays_quieter_below_the_limit(self):
        # Apple's ceiling comes down to the limit's level, so -50% plays at half of that, not half of the top.
        reg = register(adjusted(level(70), -50))
        self.assertLess(reg, register(adjusted(FULL, -50)))
        self.assertEqual(gain_writes(self.codec("cut-70"))[-1][2] & 0x7F, reg)
        self.assertAlmostEqual(self.level_db("cut-70"), expected_db(reg), delta=TOLERANCE_DB)

    def press_us(self, name, label):
        """When the press after a script's log line started, in microseconds of virtual time."""
        lines = self.logs[name].splitlines()
        at = next(i for i, line in enumerate(lines) if line.endswith(f"] {label}"))
        assert lines[at + 1].endswith("] press select")
        stamp = lines[at + 1].split("steps")[1].split("s]")[0].strip()
        seconds, micros = stamp.split(".")
        return int(seconds) * 1_000_000 + int(micros)

    def test_a_lower_limit_reaches_the_song_playing_and_a_higher_one_waits_for_the_wheel(self):
        cap = register(level(70))
        writes = gain_writes(self.codec("live"))
        chosen, raised = self.press_us("live", "choose 70"), self.press_us("live", "choose off")
        self.assertEqual(max(v & 0x7F for t, _, v in writes if t < chosen), register(FULL))
        after = [(t, v & 0x7F) for t, _, v in writes if chosen <= t < raised]
        # Apple's level stays at the top of the boosted range, so only the spoiled cache makes the driver write;
        # the write comes within a slot, 26 ms, of Select's release, 100 ms after the press.
        self.assertEqual([v for _, v in after], [cap] * WRITES_PER_CHANGE)
        self.assertLess(after[0][0] - chosen, 100_000 + 26_000 + 10_000)
        self.assertEqual([w for w in writes if w[0] >= raised], [])
        self.assertAlmostEqual(self.level_db("live", "before-hp.wav", 1), expected_db(register(FULL)),
                               delta=TOLERANCE_DB)
        self.assertAlmostEqual(self.level_db("live", "after-hp.wav", 1), expected_db(cap), delta=TOLERANCE_DB)
        self.assertAlmostEqual(self.level_db("live", "raised-hp.wav", 1), expected_db(cap), delta=TOLERANCE_DB)

    def test_the_setting_is_kept_in_two_alternating_files(self):
        self.assertIn("volume-limit: Volume Limit after EQ, 70% (register 0x69)", self.loads["again"])
        writes = gain_writes(self.codec("again"))
        self.assertTrue(all(v & 0x7F <= register(level(70)) for _, _, v in writes))
        self.assertEqual(writes[-1][2] & 0x7F, register(level(70)))
        self.assertEqual(self.file("lim-70", FILES[0]), limit_file(1, 70))
        self.assertIsNone(self.file("lim-70", FILES[1]))
        # A change in the next session goes to the other file, leaving the first.
        self.assertEqual(self.file("again", FILES[0]), limit_file(1, 70))
        self.assertEqual(self.file("again", FILES[1]), limit_file(2, 50))
        self.assertEqual(screen_rows((WORK / "again" / "settings.png").read_bytes(), SCREEN),
                         screen_rows((WORK / "lim-70" / "after.png").read_bytes(), SCREEN))

    def test_a_torn_write_keeps_the_previous_limit(self):
        self.assertIn("volume-limit: Volume Limit after EQ, 70% (register 0x69)", self.loads["torn"])
        self.assertNotIn("no good copy", self.loads["torn"])
        self.assertEqual(gain_writes(self.codec("torn"))[-1][2] & 0x7F, register(level(70)))

    def test_two_damaged_files_read_as_off_and_say_so(self):
        self.assertIn("volume-limit: RainbOS\\vollim0.set and vollim1.set hold no good copy; Volume Limit Off",
                      self.loads["damaged"])
        self.assertIn("volume-limit: Volume Limit after EQ, Off", self.loads["damaged"])
        self.assertEqual(gain_writes(self.codec("damaged"))[-1][2] & 0x7F, register(FULL))

    def test_reset_all_settings_sets_the_limit_back_to_off(self):
        # Apple's reset leaves its ceiling, which the extension had lowered; the hook puts it back with the cap.
        self.assertTrue(gain_writes(self.codec("reset")))
        self.assertEqual(gain_writes(self.codec("reset"))[-1][2] & 0x7F, register(FULL))
        self.assertAlmostEqual(self.level_db("reset"), expected_db(register(FULL)), delta=TOLERANCE_DB)
        self.assertEqual(screen_rows((WORK / "reset" / "settings.png").read_bytes(), SCREEN), SETTINGS_SCREEN)
        self.assertEqual(screen_rows((WORK / "reset" / "language.png").read_bytes(), SCREEN),
                         screen_rows((WORK / "stock-reset" / "language.png").read_bytes(), SCREEN))
        # 70% went to the first file; Reset wrote Off to the second, then the first.
        self.assertEqual(self.file("reset", FILES[1]), limit_file(2, 0))
        self.assertEqual(self.file("reset", FILES[0]), limit_file(3, 0))
        self.assertIn("volume-limit: Volume Limit after EQ, Off", self.loads["reset-again"])
        self.assertEqual(gain_writes(self.codec("reset-again"))[-1][2] & 0x7F, register(FULL))
        self.assertAlmostEqual(self.level_db("reset-again"), expected_db(register(FULL)), delta=TOLERANCE_DB)

    def test_reset_all_settings_saves_off_on_external_power(self):
        for name in ("usb-reset", "fw-reset"):
            with self.subTest(name):
                # The Settings screen equals the battery reset's below the title bar, whose battery shows charging.
                body = range(SCREEN.stop // 4, SCREEN.stop)
                self.assertEqual(screen_rows((WORK / name / "settings.png").read_bytes(), body),
                                 screen_rows((WORK / "reset" / "settings.png").read_bytes(), body))
                # 70% was in the first file; Reset wrote Off to the second, then the first, as on battery.
                self.assertEqual(self.file(name, FILES[1]), limit_file(2, 0))
                self.assertEqual(self.file(name, FILES[0]), limit_file(3, 0))
                again = f"again-{name}"
                self.assertIn("volume-limit: Volume Limit after EQ, Off", self.loads[again])
                self.assertEqual(gain_writes(self.codec(again))[-1][2] & 0x7F, register(FULL))
                self.assertAlmostEqual(self.level_db(again), expected_db(register(FULL)), delta=TOLERANCE_DB)

    def test_a_computer_holding_the_disk_keeps_the_reset_away(self):
        self.assertIn("usb: enumerated", self.logs["computer"])
        self.assertEqual(self.file("computer", FILES[0]), limit_file(1, 70))
        self.assertIsNone(self.file("computer", FILES[1]))

    def test_without_a_reset_the_limit_survives_a_restart(self):
        cap = register(level(70))
        for name in ("cancel", "cancel-again"):
            with self.subTest(name):
                writes = gain_writes(self.codec(name))
                self.assertTrue(all(v & 0x7F <= cap for _, _, v in writes))
                self.assertEqual(writes[-1][2] & 0x7F, cap)
                self.assertAlmostEqual(self.level_db(name), expected_db(cap), delta=TOLERANCE_DB)
        self.assertIn("volume-limit: Volume Limit after EQ, 70% (register 0x69)", self.loads["cancel-again"])
        self.assertEqual(self.file("cancel", FILES[0]), limit_file(1, 70))
        self.assertIsNone(self.file("cancel", FILES[1]))

    def test_as_an_eu_player_apples_lower_ceiling_stays(self):
        for name, reg in (("eu-off", register(EU)), ("eu-90", register(EU)), ("eu-70", register(level(70)))):
            with self.subTest(name):
                self.assertEqual(gain_writes(self.codec(name))[-1][2] & 0x7F, reg)
                self.assertAlmostEqual(self.level_db(name), expected_db(reg), delta=TOLERANCE_DB)

    def test_the_limit_changes_no_sample(self):
        def song(name):
            fr = frames(WORK / name / "song.wav")
            start = next(i for i, f in enumerate(fr) if f != (0, 0))
            return fr[start:]
        for ours, theirs in (("off", "none"), ("off", "stock"), ("flat-50", "none"), ("lim-70", "none"),
                             ("rnb-50", "rnb-none"), ("custom-50", "custom-none")):
            with self.subTest(f"{ours} against {theirs}"):
                a, b = song(ours), song(theirs)
                n = min(len(a), len(b))
                self.assertGreater(n, 44100 * 5)
                self.assertTrue(a[:n] == b[:n])
        # The EQs differ from Flat, so the comparisons say something.
        self.assertNotEqual(song("rnb-none")[:44100], song("none")[:44100])
        self.assertNotEqual(song("custom-none")[:44100], song("none")[:44100])
        self.assertNotEqual(song("custom-none")[:44100], song("rnb-none")[:44100])

    def test_the_screens(self):
        shots = {"settings.png": SETTINGS_SCREEN, "list.png": LIST_SCREEN, "chosen.png": CHOSEN_SCREEN,
                 "after.png": AFTER_SCREEN}
        for shot, expected in shots.items():
            with self.subTest(shot):
                self.assertEqual(screen_rows((WORK / "lim-70" / shot).read_bytes(), SCREEN), expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
