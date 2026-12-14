#!/usr/bin/env python3
"""End-to-end check of the Mono Audio extension on the 3G, in rainbow-emu --model 3g (ticket 0250).

    python3 mono-audio/test_mono_audio_3g.py

Builds RainbOS 3G's core, Mono Audio and Crossfeed against rainbos-3g, and a firmware area with the core, then boots
it several times at once on testlib libraries whose songs are a 1 kHz sine in the left channel only, and records
what the I2S output plays. 2.3 runs its output worker, and so the core's audio stages, on the COP.

- on: turns Mono Audio on in Settings, plays a song and records it. Each frame must be the mean of the two channels
  played with Mono Audio off, rounded down, in both channels.
- again: boots the disk on left, whose Settings must show Mono Audio On, and plays the song in mono.
- off, none, stock: the song played with Mono Audio left off, with no extension, and on Apple's 2.3. All three must
  be the same sample for sample, but for the 1,152 frames the core's WAV fix may add to a song's end.
- both-mono, both-cross: Crossfeed and Mono Audio together. With both on the output is Mono Audio's alone: Mono
  Audio ends the chain before Crossfeed. With Crossfeed alone on, the right channel carries the left 13 frames late.
- cost-on, cost-off: rainbos-3g's audio probe counts the COP's instructions over 5 s of a 20 s stereo tone; Mono
  Audio may add at most 12 a frame.

Needs what rainbos-3g's core/test_e2e.py needs; the cost part also needs rainbos-3g's audio probe and is skipped
without it. Everything it writes goes under build/mono-audio-3g.
"""

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from audio_3g import (AFTER_SOUND_CHECK, BOOT, BOTTOM_ROW, MEASURE, NEXT_ROW, PLAY, PLAY_FROM_BOOT, PROBE,  # noqa: E402
                      RATE, ROOT, SCREEN, TESTLIB, TO_SETTINGS, TOGGLE, VALUE_COLUMNS, build, cat, emulate, measure,
                      onset, run, segments, wav_frames)
from test_e2e import png_pixels, screen_rows  # noqa: E402

# Crossfeed's delay, as its own suite has it.
DELAY_FRAMES = 13

WORK = ROOT / "build/mono-audio-3g"
WAV_SLOT_FRAMES = 1152
TO_SETTING = TO_SETTINGS + AFTER_SOUND_CHECK


def mono(frames):
    """Mono Audio's arithmetic: each channel the mean of both, rounded down."""
    return [((left + right) >> 1, (left + right) >> 1) for left, right in frames]


def build_area():
    if not getattr(build_area, "area", None):
        build_area.area = build(WORK, HERE, HERE.parent / "crossfeed")
    return build_area.area


class MonoAudioOn3G(unittest.TestCase):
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
        cls.logs, cls.loads = emulate(WORK, cls.area, {
            "on": ("left.img", BOOT + TO_SETTINGS + AFTER_SOUND_CHECK + "screenshot off.png\n" + TOGGLE
                   + "screenshot on.png\n" + PLAY),
            "off": ("left.img", BOOT + PLAY_FROM_BOOT),
            "none": ("plain.img", BOOT + PLAY_FROM_BOOT),
            "stock": ("plain.img", BOOT + PLAY_FROM_BOOT),
            "both-mono": ("both.img", BOOT + TO_SETTING + TOGGLE + NEXT_ROW + "screenshot both.png\n" + TOGGLE
                          + PLAY),
            "both-cross": ("both.img", BOOT + TO_SETTING + TOGGLE + PLAY)})
        logs, loads = emulate(WORK, cls.area, {"again": ("on.img", BOOT + TO_SETTING + "screenshot again.png\n"
                                                         + PLAY)})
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
        self.assertEqual(max(left for left, _ in wet), max(left for left, _ in dry) >> 1)
        self.assertEqual(min(left for left, _ in wet), min(left for left, _ in dry) >> 1)

    def test_off_and_without_the_extension_the_output_is_stock_sample_for_sample(self):
        stock = segments(self.song("stock"))
        self.assertGreaterEqual(len(stock), 2)
        for name in ("off", "none"):
            with self.subTest(name):
                ours = segments(self.song(name))
                self.assertGreaterEqual(len(ours), 2)
                self.assertEqual(ours[0][:len(stock[0])], stock[0])
                self.assertTrue(0 <= len(ours[0]) - len(stock[0]) <= WAV_SLOT_FRAMES)
                n = min(len(ours[1]), len(stock[1]))
                self.assertEqual(ours[1][:n], stock[1][:n])

    def test_the_setting_shows_its_value_and_only_its_value_changes(self):
        off, on = (png_pixels((WORK / "on" / shot).read_bytes()) for shot in ("off.png", "on.png"))
        changed = {(y, x) for y in SCREEN for x in range(len(off[y])) if off[y][x] != on[y][x]}
        self.assertTrue(changed)
        self.assertTrue(all(y in BOTTOM_ROW and x in VALUE_COLUMNS for y, x in changed))
        self.assertIn("mono-audio: Mono Audio after Sound Check, Off", self.loads["on"])
        self.assertIn("menu 0x278d: 1 of 1 item added", self.loads["on"])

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

    def test_with_both_on_the_output_is_mono_alone(self):
        self.assertEqual(cat(WORK / "both-mono.img", "RainbOS/crossfeed.set")[4:8], b"\1\0\0\0")
        self.assertEqual(cat(WORK / "both-mono.img", "RainbOS/mono.set")[4:8], b"\1\0\0\0")
        dry = segments(self.song("off"))[0]
        wet = segments(self.song("both-mono"))[0]
        self.assertTrue(wet[:len(dry)] == mono(dry), "Mono Audio ends the chain before Crossfeed")

    def test_with_crossfeed_alone_on_crossfeed_still_works(self):
        frames = self.song("both-cross")
        self.assertEqual(onset(frames, 1) - onset(frames, 0), DELAY_FRAMES)
        self.assertNotEqual(frames, self.song("off"))


# The most Mono Audio may add, in COP instructions a second at 44.1 kHz: 12 a frame.
MAX_COST = 12 * RATE


class MonoAudioCostOn3G(unittest.TestCase):
    """What Mono Audio adds to the COP's instructions, counted by rainbos-3g's probe on a 20 s stereo tone."""

    @classmethod
    def setUpClass(cls):
        if not PROBE.exists():
            raise unittest.SkipTest(f"needs rainbos-3g's audio probe, {PROBE} (cd research/0250-audio-path/probe "
                                    "&& cargo build --release)")
        area = build_area()
        disk = WORK / "long1000.img"
        run(TESTLIB, "--tracks", 3, "--tone", 1000, "--seconds", 20,
            "--add", f"RainbOS/ext/mono-audio.rbx={WORK / 'mono-audio.rbx'}", "--out", disk)
        cls.cost = {mode: measure(WORK, area, disk, f"cost-{mode}", MEASURE.format(toggle=toggle))
                    for mode, toggle in (("on", "press:select "), ("off", ""))}
        on, off = cls.cost["on"][0]["Cop"], cls.cost["off"][0]["Cop"]
        print(f"mono audio adds {(on - off) / 1e6:.2f} M COP instructions/s, {(on - off) / RATE:.1f} a frame",
              file=sys.stderr)

    def test_the_output_plays_every_frame(self):
        self.assertEqual({mode: frames for mode, (_, frames) in self.cost.items()}, {"on": 5 * RATE, "off": 5 * RATE})

    def test_mono_audio_costs_at_most_12_cop_instructions_a_frame(self):
        self.assertLess(self.cost["on"][0]["Cop"] - self.cost["off"][0]["Cop"], MAX_COST)
        self.assertGreater(self.cost["on"][0]["Cop"] - self.cost["off"][0]["Cop"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
