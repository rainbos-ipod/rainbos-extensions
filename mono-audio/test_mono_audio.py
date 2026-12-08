#!/usr/bin/env python3
"""End-to-end check of the Mono Audio extension in rainbow-emu.

    python3 mono-audio/test_mono_audio.py

Builds the core, Mono Audio and Crossfeed and a firmware area with the core, then boots it in rainbow-emu several
times at once and records what the I2S output plays, on testlib libraries whose songs are a 1 kHz sine in the left
channel only:

- on: turns Mono Audio on in Settings, plays the first song and records it. Each frame must be the mean of what
  the left and right channels play with Mono Audio off, rounded down, in both channels: half the tone's amplitude
  in each, within one LSB.
- again: boots the disk on left, opens Settings, which must show Mono Audio On, and plays the song in mono.
- off, none, stock: the song played with Mono Audio left off, with no extension, and on Apple's firmware. All three
  must be the same sample for sample, the core's WAV fix aside.
- both-mono, both-cross: Crossfeed and Mono Audio together, which both load. With both on the output is the same
  mono as with Mono Audio alone: Mono Audio ends the chain before Crossfeed. With Crossfeed alone on, the right
  channel carries the left 13 frames late, as Crossfeed's own test checks.
- cost-on, cost-off: ticket 0048's audio-probe counts CPU instructions over 5 s of a 12 s stereo tone; Mono Audio
  may add at most 12 a frame.

Needs what core/test_e2e.py needs, found the same way by core/paths.py. The cost part also needs ticket 0048's
audio-probe and is skipped without it. Everything it writes goes under build/mono-audio.
"""

import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from firmware import CORE, FIRMWARE, ROOT  # noqa: E402
sys.path.insert(0, str(HERE.parent / "crossfeed"))
from paths import EMU, INSTALLER, STOCK, TESTLIB  # noqa: E402
from test_e2e import AREA_BYTES, png_pixels, run, screen_rows  # noqa: E402
from test_crossfeed import DELAY_FRAMES, onset, segments, wav_frames  # noqa: E402

WORK = ROOT / "build/mono-audio"
PROBE = Path(os.environ.get("RAINBOW_AUDIO_PROBE",
                            FIRMWARE / "research/0048-audio-path/probe/target/release/audio-probe"))
RATE = 44100
WAV_SLOT_FRAMES = 1152
SCREEN = range(128)
# Settings' last visible row, where the item after Sound Check shows highlighted, and the part that holds the value.
ROW = range(112, 128)
VALUE_COLUMNS = range(96, 160)

BOOT = "wait 12s\npress select\nwait 1s\n"
# From the main menu: Settings, then down eight rows to the first item after Sound Check, and one more for the next.
TO_SETTING = "turn 14\nwait 300ms\npress select\nwait 1s\nturn 40\nwait 500ms\n"
NEXT_ROW = "turn 5\nwait 500ms\n"
TOGGLE = "press select\nwait 1s\n"
TOP = "turn -40\nwait 300ms\n"
# Back to the main menu, then Music, Songs, and the first song, recording from the press.
PLAY = ("press menu\nwait 1500ms\n" + TOP + "press select\nwait 1s\n" + TOP + "turn 19\nwait 300ms\n"
        + "press select\nwait 1s\nrecord song.wav\npress select\nwait 1500ms\nrecord-stop\n")
PLAY_FROM_BOOT = ("press select\nwait 1s\nturn 19\nwait 300ms\npress select\nwait 1s\nrecord song.wav\npress select\n"
                  "wait 1500ms\nrecord-stop\n")


def mono(frames):
    """Mono Audio's arithmetic: each channel the mean of both, rounded down."""
    return [((left + right) >> 1, (left + right) >> 1) for left, right in frames]


def build_area():
    area = WORK / "area.bin"
    if getattr(build_area, "done", False):
        return area
    for p in (STOCK, EMU, INSTALLER, TESTLIB):
        if not p.exists():
            raise unittest.SkipTest(f"{p} is missing; see core/test_e2e.py")
    WORK.mkdir(parents=True, exist_ok=True)
    run(sys.executable, CORE / "build.py", "--stock", STOCK, "--out", WORK / "core")
    for ext in (HERE, HERE.parent / "crossfeed"):
        run(sys.executable, CORE / "build_ext.py", "--stock", STOCK, "--out", WORK, ext)
    stock_area = WORK / "stock-area.bin"
    stock_area.write_bytes(STOCK.read_bytes().ljust(AREA_BYTES, b"\0"))
    base = WORK / "base.bin"
    for p in (base, base.with_name(base.name + ".json")):
        p.unlink(missing_ok=True)
    run(INSTALLER, "backup", "--file", stock_area, "--out", base)
    run(INSTALLER, "build", "--stock", STOCK, "--base", base, "--patch", WORK / "core/rainbos-core.json",
        "--out", area)
    build_area.done = True
    return area


def emulate(area, runs, at_once=3):
    """Boots each run, (disk, script) by name, on the area or, for "stock", Apple's firmware, a few at a time.
    Returns each run's log and the load.txt it left."""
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
            firmware = STOCK if name == "stock" else area
            procs[name] = subprocess.Popen(
                [str(EMU), "--firmware", str(firmware), "--disk", str(WORK / disk), "--board", "0x50013",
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


class MonoAudioInEmulator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.area = build_area()
        mono_rbx = f"RainbOS/ext/mono-audio.rbx={WORK / 'mono-audio.rbx'}"
        cross_rbx = f"RainbOS/ext/crossfeed.rbx={WORK / 'crossfeed.rbx'}"
        tone = ("--tracks", 10, "--tone", 1000, "--left-only")
        run(TESTLIB, *tone, "--add", mono_rbx, "--out", WORK / "left.img")
        run(TESTLIB, *tone, "--out", WORK / "plain.img")
        # Crossfeed first, so it loads first and its item comes first after Sound Check, with Mono Audio after it.
        run(TESTLIB, *tone, "--add", cross_rbx, "--add", mono_rbx, "--out", WORK / "both.img")
        cls.logs, cls.loads = emulate(cls.area, {
            "on": ("left.img", BOOT + TO_SETTING + "screenshot off.png\n" + TOGGLE + "screenshot on.png\n" + PLAY),
            "off": ("left.img", BOOT + PLAY_FROM_BOOT),
            "none": ("plain.img", BOOT + PLAY_FROM_BOOT),
            "stock": ("plain.img", BOOT + PLAY_FROM_BOOT),
            "both-mono": ("both.img", BOOT + TO_SETTING + TOGGLE + NEXT_ROW + "screenshot both.png\n" + TOGGLE
                          + PLAY),
            "both-cross": ("both.img", BOOT + TO_SETTING + TOGGLE + PLAY)})
        logs, loads = emulate(cls.area, {"again": ("on.img", BOOT + TO_SETTING + "screenshot again.png\n" + PLAY)})
        cls.logs.update(logs)
        cls.loads.update(loads)

    def song(self, name):
        return wav_frames(WORK / name / "song.wav")

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_a_left_only_tone_plays_at_half_amplitude_in_both_channels(self):
        dry, wet = segments(self.song("off"))[0], segments(self.song("on"))[0]
        self.assertGreater(len(dry), RATE // 2)
        self.assertTrue(all(right == 0 for _, right in dry), "the tone is in the left channel only")
        self.assertTrue(wet[:len(dry)] == mono(dry), "each frame is the mean of the two channels, rounded down")
        self.assertTrue(all(left == right and abs(2 * left - dry_left) <= 1
                            for (left, right), (dry_left, _) in zip(wet, dry)))
        self.assertEqual(max(left for left, _ in wet), max(left for left, _ in dry) >> 1)
        self.assertEqual(min(left for left, _ in wet), min(left for left, _ in dry) >> 1)

    def test_off_and_without_the_extension_the_output_is_stock_sample_for_sample(self):
        # Stock stops each WAV song 1,152 frames short of its end; the core's WAV fix plays them.
        stock = segments(self.song("stock"))
        self.assertGreaterEqual(len(stock), 2)
        for name in ("off", "none"):
            with self.subTest(name):
                ours = segments(self.song(name))
                self.assertGreaterEqual(len(ours), 2)
                self.assertEqual(ours[0][:len(stock[0])], stock[0])
                self.assertEqual(len(ours[0]), len(stock[0]) + WAV_SLOT_FRAMES)
                n = min(len(ours[1]), len(stock[1]))
                self.assertEqual(ours[1][:n], stock[1][:n])

    def test_the_setting_shows_its_value_and_only_its_value_changes(self):
        off, on = (png_pixels((WORK / "on" / shot).read_bytes()) for shot in ("off.png", "on.png"))
        changed = {(y, x) for y in SCREEN for x in range(len(off[y])) if off[y][x] != on[y][x]}
        self.assertTrue(changed)
        self.assertTrue(all(y in ROW and x in VALUE_COLUMNS for y, x in changed))
        self.assertIn("mono-audio: Mono Audio after Sound Check, Off", self.loads["on"])

    def test_the_setting_survives_a_restart(self):
        self.assertIn("mono-audio: Mono Audio after Sound Check, On", self.loads["again"])
        self.assertEqual(screen_rows((WORK / "again" / "again.png").read_bytes(), SCREEN),
                         screen_rows((WORK / "on" / "on.png").read_bytes(), SCREEN))
        dry, wet = segments(self.song("off"))[0], segments(self.song("again"))[0]
        self.assertTrue(wet[:len(dry)] == mono(dry))

    def test_crossfeed_and_mono_audio_load_together(self):
        for name in ("both-mono", "both-cross"):
            load = self.loads[name]
            self.assertNotIn("refuse", load, name)
            self.assertIn("load crossfeed.rbx", load, name)
            self.assertIn("load mono-audio.rbx", load, name)

    def setting(self, name, file):
        r = subprocess.run([str(TESTLIB), "cat", str(WORK / f"{name}.img"), f"RainbOS/{file}"], capture_output=True)
        return r.stdout[4:8] if r.returncode == 0 else None

    def test_with_both_on_the_output_is_mono_alone(self):
        self.assertEqual(self.setting("both-mono", "crossfeed.set"), b"\1\0\0\0")
        self.assertEqual(self.setting("both-mono", "mono.set"), b"\1\0\0\0")
        dry = segments(self.song("off"))[0]
        wet = segments(self.song("both-mono"))[0]
        self.assertTrue(wet[:len(dry)] == mono(dry), "Mono Audio ends the chain before Crossfeed")

    def test_with_crossfeed_alone_on_crossfeed_still_works(self):
        frames = self.song("both-cross")
        self.assertEqual(onset(frames, 1) - onset(frames, 0), DELAY_FRAMES)
        self.assertNotEqual(frames, self.song("off"))


# research/0085-crossfeed/measure.sh's walk for the probe: Mono Audio on in Settings or left off, then the first song,
# counted for 5 s from 2 s in.
MEASURE = ("wait:10000 press:select turn:14 press:select turn:40 {toggle}press:menu turn:-40 press:select turn:-40 "
           "turn:19 press:select press:select wait:2000 measure:5000:play")
# The most Mono Audio may add, in CPU instructions a second at 44.1 kHz: 12 a frame.
MAX_COST = 12 * RATE


class MonoAudioCost(unittest.TestCase):
    """What Mono Audio adds to the CPU's instructions, counted by ticket 0048's probe on a 12 s stereo tone."""

    @classmethod
    def setUpClass(cls):
        if not PROBE.exists():
            raise unittest.SkipTest("needs ticket 0048's audio-probe (cd research/0048-audio-path/probe && "
                                    "cargo build --release)")
        area = build_area()
        disk = WORK / "long1000.img"
        run(TESTLIB, "--tracks", 3, "--tone", 1000, "--seconds", 12,
            "--add", f"RainbOS/ext/mono-audio.rbx={WORK / 'mono-audio.rbx'}", "--out", disk)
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
        print(f"mono audio adds {(cls.cpu['on'] - cls.cpu['off']) / 1e6:.2f} M instructions/s, "
              f"{(cls.cpu['on'] - cls.cpu['off']) / RATE:.1f} a frame", file=sys.stderr)

    def test_the_output_plays_every_frame(self):
        self.assertEqual(self.frames, {"on": 5 * RATE, "off": 5 * RATE})

    def test_mono_audio_costs_at_most_12_instructions_a_frame(self):
        self.assertLess(self.cpu["on"] - self.cpu["off"], MAX_COST)


if __name__ == "__main__":
    unittest.main(verbosity=2)
