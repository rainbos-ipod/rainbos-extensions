#!/usr/bin/env python3
"""End-to-end check of the Crossfeed extension in rainbow-emu.

    python3 crossfeed/test_crossfeed.py

Builds the core and Crossfeed and a firmware area with the core, then boots it in rainbow-emu several times at once
and records what the I2S output plays:

- on-100, on-2205: testlib libraries whose songs are a sine in the left channel only. Each turns Crossfeed on in
  Settings, plays the first song and records it. The right channel must carry the left at the designed delay and
  level, and less of it at 2,205 Hz than at 100 Hz.
- again: boots the disk on-100 left, opens Settings, which must show Crossfeed On, and plays the song with the
  crossfeed still applied.
- off, stock: the 100 Hz library played with Crossfeed left off, and on Apple's firmware. The two must be the same
  sample for sample.
- both-on, both-off: a 1 kHz sine in both channels, with Crossfeed on and off. With off and on-100 they check that
  the first song plays the design's arithmetic, worked here in Python, sample for sample.
- cost-on, cost-off: ticket 0048's audio-probe counts CPU instructions over 5 s of a 12 s stereo tone; Crossfeed may
  add at most 36 a frame.
- mp3-320-on, mp3-320-off, aac-256-on, aac-256-off: ticket 0048's test music at the highest bit rates it measured,
  recorded for 5 s from 2 s into the song. The output must play every frame of the window with Crossfeed on.

Needs what core/test_e2e.py needs, found the same way by core/paths.py. The MP3 and AAC part also needs ffmpeg, lame,
afconvert and ticket 0048's audio-probe, and is skipped without them. Everything it writes goes under
build/crossfeed.

RAINBOS_MODEL=ipod-mini-2g runs it on the mini 2G (firmware.py, emu_model.py), with the probe from rainbos-4g's
research/ to build the MP3 and AAC disks. The cost part counts with the probe's own 4G mono and is skipped there. On a
mini core without the WAV fix (ticket 0229), off plays stock's songs whole. RAINBOS_MODEL=ipod-4g-color runs it on
the 4G Color's RetailOS 1.2.1 in the same way.
"""

import math
import os
import shutil
import struct
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from firmware import BUILD_EXT, CORE, FIRMWARE, ROOT  # noqa: E402
from paths import EMU, STOCK, TESTLIB  # noqa: E402
from test_e2e import png_pixels, run, screen_rows  # noqa: E402
from emu_model import COLOR, EMU_ARGS, FOUR_G, NEEDS, SCREEN, build_area as build_core_area  # noqa: E402

WORK = ROOT / "build/crossfeed"
# Ticket 0048's probe, which builds a library whose songs are one encoded file. It lives in rainbos-4g.
PROBE = Path(os.environ.get("RAINBOW_AUDIO_PROBE", (FIRMWARE if FOUR_G else Path(os.environ.get(
    "RAINBOS_FIRMWARE", ROOT.parent / "rainbos-4g"))) / "research/0048-audio-path/probe/target/release/audio-probe"))
RATE = 44100

# The design, from README.md: the opposite channel, delayed 13 frames, low-passed by a one-pole filter at 700 Hz,
# 4.5 dB below the direct path at low frequencies. The direct and cross gains add up to one, so the direct path is
# 20 log10(1 / (1 + 10^(-4.5 / 20))) = -4.06 dB.
DELAY_FRAMES = 13
CROSS_DB = -4.5
CUTOFF_HZ = 700
DIRECT_DB = -4.06
# testlib's tone peaks at 16,384.
TONE_PEAK = 16384
# The frames Apple's WAV decoder reads a slot, which stock loses at the end of every WAV song, and whether the core's
# WAV fix plays them.
WAV_SLOT_FRAMES = 1152
WAV_FIX = "WAV_FIXES = [" in (CORE / "build.py").read_text()
# Settings' last visible row, where Crossfeed shows highlighted after Sound Check, and the part of it that holds the
# value: 160 by 128 pixels on the 4G mono, 138 by 110 on the mini, whose rows are 18 high, and 220 by 176 on the 4G
# Color, whose rows are 22 high and whose screenshots hold three bytes a pixel, RGB, so its columns count bytes.
if COLOR:
    ROW, VALUE_COLUMNS = range(154, 176), range(3 * 150, 3 * 220)
else:
    ROW = range(112, 128) if FOUR_G else range(92, 110)
    VALUE_COLUMNS = range(96, 160) if FOUR_G else range(80, 138)

BOOT = "wait 12s\npress select\nwait 1s\n"
# From the main menu: Settings, then down eight rows to Crossfeed, after Sound Check. On the 4G Color Settings is the
# main menu's fourth row, after Photos, and Crossfeed is a row further down than a turn of 40 reaches.
TO_SETTING = ("turn 19\nwait 300ms\npress select\nwait 1s\nturn 45\nwait 500ms\n" if COLOR else
              "turn 14\nwait 300ms\npress select\nwait 1s\nturn 40\nwait 500ms\n")
TOGGLE = "press select\nwait 1s\n"
# Back to the main menu, then Music, Songs, and play the first song, recording from the press. The first turn after
# Menu can lose up to four positions, so each list is turned to its top first.
TOP = "turn -40\nwait 300ms\n"
# How long a recording runs from the press, so that the second song starts in it: on the mini with the core's WAV fix,
# the first join takes about 520 ms in rainbow-emu, where stock's takes 42 ms.
RECORD = "wait 1500ms\n" if FOUR_G else "wait 2500ms\n"
PLAY = ("press menu\nwait 1500ms\n" + TOP + "press select\nwait 1s\n" + TOP + "turn 19\nwait 300ms\n"
        + "press select\nwait 1s\nrecord song.wav\npress select\n" + RECORD + "record-stop\n")
# Stock and a player with Crossfeed off: Music, Songs, the first song, the first turn after boot losing four positions.
PLAY_FROM_BOOT = ("press select\nwait 1s\nturn 19\nwait 300ms\npress select\nwait 1s\nrecord song.wav\npress select\n"
                  + RECORD + "record-stop\n")


def wav_frames(path):
    """The (left, right) frames of one of rainbow-emu's 16-bit stereo WAVs."""
    data = path.read_bytes()
    at = data.index(b"data") + 8
    n = (len(data) - at) // 4
    return list(struct.iter_unpack("<hh", data[at:at + 4 * n]))


def onset(frames, channel):
    return next(i for i, f in enumerate(frames) if f[channel])


def level_db(frames, channel, start, count):
    """The RMS of a channel over count frames from start, in dB relative to testlib's tone."""
    rms = math.sqrt(sum(f[channel] ** 2 for f in frames[start:start + count]) / count)
    return 20 * math.log10(rms / (TONE_PEAK / math.sqrt(2)))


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


def one_pole_db(hz):
    """The gain of a one-pole low-pass at CUTOFF_HZ, as a digital filter at 44.1 kHz with its pole at
    exp(-2 pi fc / fs)."""
    a = 1 - math.exp(-2 * math.pi * CUTOFF_HZ / RATE)
    w = 2 * math.pi * hz / RATE
    return 20 * math.log10(a / abs(1 - (1 - a) * complex(math.cos(w), -math.sin(w))))


def crossfeed_model(frames):
    """README.md's arithmetic, frame by frame from silence: gains in Q15, the low-pass step in Q16 and its state
    with 14 fractional bits, each product to 64 bits, kept to 32, as C on the ARM keeps it."""
    def s32(x):
        return (x + (1 << 31)) % (1 << 32) - (1 << 31)

    direct, lowpass = 20536, 6221
    cross = 32768 - direct
    ring, lp_l, lp_r, out = [(0, 0)] * DELAY_FRAMES, 0, 0, []
    for i, (left, right) in enumerate(frames):
        then_l, then_r = ring[i % DELAY_FRAMES]
        ring[i % DELAY_FRAMES] = (left, right)
        lp_l = s32(lp_l + s32(((then_l << 14) - lp_l) * lowpass >> 16))
        lp_r = s32(lp_r + s32(((then_r << 14) - lp_r) * lowpass >> 16))
        mix_l = s32(left * direct + s32(lp_r * cross >> 14) + (1 << 14)) >> 15
        mix_r = s32(right * direct + s32(lp_l * cross >> 14) + (1 << 14)) >> 15
        out.append((s32(mix_l << 16) >> 16, s32(mix_r << 16) >> 16))
    return out


def build_area():
    """Builds the core and Crossfeed, and a firmware area with the core, once for both test classes."""
    area = WORK / "area.bin"
    if getattr(build_area, "done", False):
        return area
    for p in NEEDS:
        if not p.exists():
            raise unittest.SkipTest(f"{p} is missing; see core/test_e2e.py")
    WORK.mkdir(parents=True, exist_ok=True)
    run(sys.executable, *BUILD_EXT, "--stock", STOCK, "--out", WORK, HERE)
    build_core_area(WORK)
    build_area.done = True
    return area


def emulate(area, runs):
    """Boots each run at once, (disk, script) by name, on the area or, for "stock", Apple's firmware. Returns each
    run's log and the load.txt it left."""
    procs, logs, loads = {}, {}, {}
    for name, (disk, script) in runs.items():
        (WORK / f"{name}.txt").write_text(script)
        out = WORK / name
        shutil.rmtree(out, ignore_errors=True)
        (WORK / f"{name}.img").unlink(missing_ok=True)
        out.mkdir()
        firmware = STOCK if name.startswith("stock") else area
        procs[name] = subprocess.Popen(
            [str(EMU), "--firmware", str(firmware), "--disk", str(WORK / disk), *EMU_ARGS,
             "--quiet", "--power", "battery", "--script", str(WORK / f"{name}.txt"), "--out", str(out),
             "--save-disk", str(WORK / f"{name}.img")],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for name, p in procs.items():
        output = p.communicate()[0]
        log = WORK / name / "run.log"
        logs[name] = output + (log.read_text() if log.exists() else "")
        r = subprocess.run([str(TESTLIB), "cat", str(WORK / f"{name}.img"), "RainbOS/load.txt"],
                           capture_output=True, text=True)
        loads[name] = r.stdout if r.returncode == 0 else None
    return logs, loads


class CrossfeedInEmulator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.area = build_area()
        for hz in (100, 2205):
            run(TESTLIB, "--tracks", 10, "--tone", hz, "--left-only",
                "--add", f"RainbOS/ext/crossfeed.rbx={WORK / 'crossfeed.rbx'}", "--out", WORK / f"left{hz}.img")
        run(TESTLIB, "--tracks", 10, "--tone", 1000, "--add", f"RainbOS/ext/crossfeed.rbx={WORK / 'crossfeed.rbx'}",
            "--out", WORK / "both1000.img")

        cls.logs, cls.loads = emulate(cls.area, {
            "on-100": ("left100.img",
                       BOOT + TO_SETTING + "screenshot off.png\n" + TOGGLE + "screenshot on.png\n" + PLAY),
            "on-2205": ("left2205.img", BOOT + TO_SETTING + TOGGLE + PLAY),
            "off": ("left100.img", BOOT + PLAY_FROM_BOOT),
            "both-on": ("both1000.img", BOOT + TO_SETTING + TOGGLE + PLAY),
            "both-off": ("both1000.img", BOOT + PLAY_FROM_BOOT),
            "stock": ("left100.img", BOOT + PLAY_FROM_BOOT)})
        logs, loads = emulate(cls.area, {"again": ("on-100.img", BOOT + TO_SETTING + "screenshot again.png\n" + PLAY)})
        cls.logs.update(logs)
        cls.loads.update(loads)

    def song(self, name):
        return wav_frames(WORK / name / "song.wav")

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_the_right_channel_carries_the_left_at_the_designed_delay_and_level(self):
        frames = self.song("on-100")
        left = onset(frames, 0)
        self.assertEqual(onset(frames, 1) - left, DELAY_FRAMES)
        # Half a second from a tenth of a second in: 50 cycles at 100 Hz, past the filter's settling.
        start, count = left + RATE // 10, RATE // 2
        self.assertAlmostEqual(level_db(frames, 0, start, count), DIRECT_DB, delta=0.05)
        self.assertAlmostEqual(level_db(frames, 1, start, count) - level_db(frames, 0, start, count),
                               CROSS_DB + one_pole_db(100), delta=0.05)


    def test_each_song_plays_the_designed_arithmetic_sample_for_sample(self):
        # The first song from silence: with Crossfeed off the core plays the song's samples, so the model of what
        # Crossfeed does to them is what it must play with Crossfeed on, through the 13 frames it delays.
        for on, off in (("on-100", "off"), ("both-on", "both-off")):
            dry, wet = segments(self.song(off))[0], segments(self.song(on))[0]
            self.assertGreater(len(dry), RATE // 2, on)
            self.assertTrue(wet[:len(dry)] == crossfeed_model(dry), f"{on} differs from the model")

    def test_the_crossfeed_is_low_passed(self):
        frames = self.song("on-2205")
        start, count = onset(frames, 0) + RATE // 10, RATE // 2
        self.assertAlmostEqual(level_db(frames, 1, start, count) - level_db(frames, 0, start, count),
                               CROSS_DB + one_pole_db(2205), delta=0.05)
        low = self.song("on-100")
        low_start = onset(low, 0) + RATE // 10
        self.assertLess(level_db(frames, 1, start, count) - level_db(frames, 0, start, count),
                        level_db(low, 1, low_start, count) - level_db(low, 0, low_start, count) - 9)

    def test_with_crossfeed_off_the_output_is_stock_sample_for_sample(self):
        # Stock stops each WAV song 1,152 frames short of its end; the core's WAV fix plays them, so a whole song
        # with Crossfeed off is stock's and then those frames.
        off, stock = segments(self.song("off")), segments(self.song("stock"))
        self.assertGreaterEqual(len(stock), 2)
        self.assertGreaterEqual(len(off), 2)
        self.assertEqual(off[0][:len(stock[0])], stock[0])
        self.assertEqual(len(off[0]), len(stock[0]) + WAV_SLOT_FRAMES * WAV_FIX)
        n = min(len(off[1]), len(stock[1]))
        self.assertEqual(off[1][:n], stock[1][:n])
        self.assertTrue(all(f[1] == 0 for f in self.song("off")))

    def test_the_setting_shows_its_value_and_only_its_value_changes(self):
        off, on = (png_pixels((WORK / "on-100" / shot).read_bytes()) for shot in ("off.png", "on.png"))
        changed = {(y, x) for y in SCREEN for x in range(len(off[y])) if off[y][x] != on[y][x]}
        self.assertTrue(changed)
        self.assertTrue(all(y in ROW and x in VALUE_COLUMNS for y, x in changed))
        self.assertIn("crossfeed: Crossfeed after Sound Check, Off", self.loads["on-100"])

    def test_the_setting_survives_a_restart(self):
        self.assertIn("crossfeed: Crossfeed after Sound Check, On", self.loads["again"])
        self.assertEqual(screen_rows((WORK / "again" / "again.png").read_bytes(), SCREEN),
                         screen_rows((WORK / "on-100" / "on.png").read_bytes(), SCREEN))
        frames = self.song("again")
        self.assertEqual(onset(frames, 1) - onset(frames, 0), DELAY_FRAMES)



# Ticket 0048's test music: 20 s of pink noise and two tones at about -6 dBFS, at the highest bit rates measured
# there, MP3 at 320 kb/s (LAME) and AAC at 256 kb/s (Apple's encoder).
MUSIC = ("-f lavfi -i anoisesrc=color=pink:amplitude=0.35:seed=7:duration=20,aformat=channel_layouts=stereo "
         "-f lavfi -i sine=frequency=220:duration=20 -f lavfi -i sine=frequency=1760:duration=20 "
         "-filter_complex [0][1][2]amix=inputs=3:normalize=0,volume=0.9 -ar 44100 -c:a pcm_s16le")
SONG_MS = 20000
RECORD_S = 5
# Crossfeed on, then 5 s recorded from 2 s into the first song; the same with Crossfeed left off.
DECODE_ON = (BOOT + TO_SETTING + TOGGLE + PLAY.replace("record song.wav\n", "").replace(
    RECORD + "record-stop\n", f"wait 2s\nrecord song.wav\nwait {RECORD_S}s\nrecord-stop\n"))
DECODE_OFF = (BOOT + PLAY_FROM_BOOT.replace("record song.wav\n", "").replace(
    RECORD + "record-stop\n", f"wait 2s\nrecord song.wav\nwait {RECORD_S}s\nrecord-stop\n"))


class CrossfeedOnMp3AndAac(unittest.TestCase):
    """MP3 at 320 kb/s and AAC at 256 kb/s play with Crossfeed on and the I2S output never runs dry."""

    @classmethod
    def setUpClass(cls):
        if not PROBE.exists() or not all(shutil.which(t) for t in ("ffmpeg", "lame", "afconvert")):
            raise unittest.SkipTest("needs ffmpeg, lame, afconvert and ticket 0048's audio-probe "
                                    "(cd research/0048-audio-path/probe && cargo build --release)")
        cls.area = build_area()
        media = WORK / "media"
        media.mkdir(exist_ok=True)
        wav = media / "music.wav"
        run("ffmpeg", "-loglevel", "error", "-y", *MUSIC.split(), wav)
        run("lame", "--quiet", "-b", 320, wav, media / "music320.mp3")
        run("afconvert", "-f", "m4af", "-d", "aac", "-b", 256000, wav, media / "music256.m4a")
        rbx = f"RainbOS/ext/crossfeed.rbx={WORK / 'crossfeed.rbx'}"
        run(PROBE, "mkimg", "--kind", "mp3", "--audio", media / "music320.mp3", "--ms", SONG_MS, "--add", rbx,
            "--out", WORK / "mp3-320.img")
        run(PROBE, "mkimg", "--kind", "m4a", "--audio", media / "music256.m4a", "--ms", SONG_MS, "--add", rbx,
            "--out", WORK / "aac-256.img")
        cls.logs, cls.loads = emulate(cls.area, {
            f"{kind}-{mode}": (f"{kind}.img", script)
            for kind in ("mp3-320", "aac-256") for mode, script in (("on", DECODE_ON), ("off", DECODE_OFF))})

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_the_output_plays_every_frame_with_crossfeed_on(self):
        for kind in ("mp3-320", "aac-256"):
            with self.subTest(kind):
                on, off = (wav_frames(WORK / f"{kind}-{mode}" / "song.wav") for mode in ("on", "off"))
                self.assertIn("crossfeed: Crossfeed after Sound Check", self.loads[f"{kind}-on"])
                self.assertEqual(len(on), RECORD_S * RATE)
                self.assertEqual(len(off), RECORD_S * RATE)
                self.assertNotEqual(on, off)
                self.assertTrue(any(f != (0, 0) for f in on))


# research/0085-crossfeed/measure.sh's walk for the probe: Crossfeed on in Settings or left off, then the first song,
# counted for 5 s from 2 s in.
MEASURE = ("wait:10000 press:select turn:14 press:select turn:40 {toggle}press:menu turn:-40 press:select turn:-40 "
           "turn:19 press:select press:select wait:2000 measure:5000:play")
# The most Crossfeed may add, in CPU instructions a second at 44.1 kHz: 36 a frame. The C loop took 44.
MAX_COST = 36 * RATE


class CrossfeedCost(unittest.TestCase):
    """What Crossfeed adds to the CPU's instructions, counted by ticket 0048's probe on a 12 s stereo tone."""

    @classmethod
    def setUpClass(cls):
        if not FOUR_G:
            raise unittest.SkipTest("ticket 0048's audio-probe runs the 4G mono only")
        if not PROBE.exists():
            raise unittest.SkipTest("needs ticket 0048's audio-probe (cd research/0048-audio-path/probe && "
                                    "cargo build --release)")
        area = build_area()
        disk = WORK / "long1000.img"
        run(TESTLIB, "--tracks", 3, "--tone", 1000, "--seconds", 12,
            "--add", f"RainbOS/ext/crossfeed.rbx={WORK / 'crossfeed.rbx'}", "--out", disk)
        procs = {}
        for mode, toggle in (("on", "press:select "), ("off", "")):
            out = WORK / f"cost-{mode}"
            shutil.rmtree(out, ignore_errors=True)
            steps = [a for step in MEASURE.format(toggle=toggle).split() for a in ("--do", step)]
            procs[mode] = subprocess.Popen([str(PROBE), "run", "--firmware", str(area), "--disk", str(disk),
                                            "--out", str(out), *steps], stdout=subprocess.DEVNULL,
                                           stderr=subprocess.DEVNULL)
        cls.cpu, cls.frames = {}, {}
        for mode, p in procs.items():
            p.wait()
            text = (WORK / f"cost-{mode}" / "play.busy.txt").read_text()
            cls.cpu[mode] = int(text.split("Cpu instructions ")[1].split()[0]) / 5
            cls.frames[mode] = int(text.split("i2s_frames ")[1].split()[0])
        print(f"crossfeed adds {(cls.cpu['on'] - cls.cpu['off']) / 1e6:.2f} M instructions/s, "
              f"{(cls.cpu['on'] - cls.cpu['off']) / RATE:.1f} a frame", file=sys.stderr)

    def test_the_output_plays_every_frame(self):
        self.assertEqual(self.frames, {"on": 5 * RATE, "off": 5 * RATE})

    def test_crossfeed_costs_at_most_36_instructions_a_frame(self):
        self.assertLess(self.cpu["on"] - self.cpu["off"], MAX_COST)


if __name__ == "__main__":
    unittest.main(verbosity=2)
