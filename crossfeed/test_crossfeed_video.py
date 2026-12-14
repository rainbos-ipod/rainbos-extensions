#!/usr/bin/env python3
"""End-to-end check of Crossfeed on the iPod Video in rainbow-emu (ticket 0243).

    RAINBOS_MODEL=ipod-video-5g python3 crossfeed/test_crossfeed_video.py
    RAINBOS_MODEL=ipod-video-5-5g python3 crossfeed/test_crossfeed_video.py

The Video's counterpart of test_crossfeed.py, for the model RAINBOS_MODEL names; it skips for any other.
videotest.py says what it needs. Builds the RainbOS Video core and Crossfeed, boots them several times at once and
records the I2S output:

- on-100, on-2205: songs that are a sine in the left channel only, with Crossfeed turned on in Settings. The right
  channel carries the left at the designed delay and level, and less of it at 2,205 Hz than at 100 Hz.
- again: boots the disk on-100 left, shows Crossfeed On in Settings, and plays with the crossfeed applied.
- off, stock: the 100 Hz songs with Crossfeed left off, and on Apple's firmware: the same, sample for sample.
- both-on, both-off: a 1 kHz sine in both channels. With off and on-100 they check that the first song plays the
  design's arithmetic, worked here in Python, sample for sample.

test_crossfeed.py's instruction count and its MP3 and AAC runs need ticket 0048's audio-probe, which runs the 4G
mono only, so they are not here. Everything it writes goes under build/crossfeed-<model>.
"""

import math
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from videotest import (AFTER_SOUND_CHECK, BOOT, LAST_ROW, MODEL, PLAY, PLAY_FROM_BOOT, RATE, ROOT,  # noqa: E402
                       TESTLIB, TO_SETTINGS, TOGGLE, VALUE_COLUMNS, build, cat, changed_pixels, clean, emulate,
                       onset, run, same_start, skip_unless_video, to_row, tone, wav_frames)

WORK = ROOT / f"build/crossfeed-{MODEL}"
# The design, from README.md, as test_crossfeed.py states it.
DELAY_FRAMES = 13
CROSS_DB = -4.5
CUTOFF_HZ = 700
DIRECT_DB = -4.06
TONE_PEAK = 16384
TO_SETTING = TO_SETTINGS + to_row(AFTER_SOUND_CHECK)


def level_db(frames, channel, start, count):
    """The RMS of a channel over count frames from start, in dB relative to testlib's tone."""
    rms = math.sqrt(sum(f[channel] ** 2 for f in frames[start:start + count]) / count)
    return 20 * math.log10(rms / (TONE_PEAK / math.sqrt(2)))


def one_pole_db(hz):
    """The gain of a one-pole low-pass at CUTOFF_HZ, as a digital filter at 44.1 kHz with its pole at
    exp(-2 pi fc / fs)."""
    a = 1 - math.exp(-2 * math.pi * CUTOFF_HZ / RATE)
    w = 2 * math.pi * hz / RATE
    return 20 * math.log10(a / abs(1 - (1 - a) * complex(math.cos(w), -math.sin(w))))


def crossfeed_model(frames):
    """README.md's arithmetic, frame by frame from silence, as test_crossfeed.py works it: gains in Q15, the low-pass
    step in Q16 and its state with 14 fractional bits, each product to 64 bits, kept to 32."""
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


class CrossfeedOnTheVideo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        skip_unless_video()
        image = build(WORK, (HERE,))
        rbx = f"RainbOS/ext/crossfeed.rbx={WORK / 'crossfeed.rbx'}"
        for hz in (100, 2205):
            run(TESTLIB, "--tracks", 10, "--tone", hz, "--left-only", "--add", rbx, "--out", WORK / f"left{hz}.img")
        run(TESTLIB, "--tracks", 10, "--tone", 1000, "--add", rbx, "--out", WORK / "both1000.img")
        cls.logs, cls.loads = emulate(WORK, image, {
            "on-100": ("left100.img",
                       BOOT + TO_SETTING + "screenshot off.png\n" + TOGGLE + "screenshot on.png\n" + PLAY),
            "on-2205": ("left2205.img", BOOT + TO_SETTING + TOGGLE + PLAY),
            "off": ("left100.img", BOOT + PLAY_FROM_BOOT),
            "both-on": ("both1000.img", BOOT + TO_SETTING + TOGGLE + PLAY),
            "both-off": ("both1000.img", BOOT + PLAY_FROM_BOOT),
            "stock": ("left100.img", BOOT + PLAY_FROM_BOOT)})
        logs, loads = emulate(WORK, image, {"again": ("on-100.img", BOOT + TO_SETTING + "screenshot again.png\n"
                                                      + PLAY)})
        cls.logs.update(logs)
        cls.loads.update(loads)

    @classmethod
    def tearDownClass(cls):
        clean(WORK)

    def song(self, name):
        return tone(wav_frames(WORK / name / "song.wav"))

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_the_right_channel_carries_the_left_at_the_designed_delay_and_level(self):
        frames = self.song("on-100")
        left = onset(frames, 0)
        self.assertEqual(onset(frames, 1) - left, DELAY_FRAMES)
        start, count = left + RATE // 10, RATE // 2
        self.assertAlmostEqual(level_db(frames, 0, start, count), DIRECT_DB, delta=0.05)
        self.assertAlmostEqual(level_db(frames, 1, start, count) - level_db(frames, 0, start, count),
                               CROSS_DB + one_pole_db(100), delta=0.05)

    def test_each_song_plays_the_designed_arithmetic_sample_for_sample(self):
        for on, off in (("on-100", "off"), ("both-on", "both-off")):
            dry, wet = same_start(self.song(off), self.song(on))
            self.assertGreater(len(dry), RATE // 2, on)
            self.assertTrue(wet == crossfeed_model(dry), f"{on} differs from the model")

    def test_the_crossfeed_is_low_passed(self):
        frames = self.song("on-2205")
        start, count = onset(frames, 0) + RATE // 10, RATE // 2
        high = level_db(frames, 1, start, count) - level_db(frames, 0, start, count)
        self.assertAlmostEqual(high, CROSS_DB + one_pole_db(2205), delta=0.05)
        low = self.song("on-100")
        low_start = onset(low, 0) + RATE // 10
        self.assertLess(high, level_db(low, 1, low_start, count) - level_db(low, 0, low_start, count) - 9)

    def test_with_crossfeed_off_the_output_is_stock_sample_for_sample(self):
        off, stock = same_start(self.song("off"), self.song("stock"))
        self.assertGreater(len(stock), RATE // 2)
        self.assertEqual(off, stock)
        self.assertTrue(all(right == 0 for _, right in off))

    def test_the_setting_shows_its_value_and_only_its_value_changes(self):
        changed = changed_pixels(WORK / "on-100/off.png", WORK / "on-100/on.png")
        self.assertTrue(changed)
        self.assertTrue(all(y in LAST_ROW and x in VALUE_COLUMNS for y, x in changed), sorted(changed)[:5])
        self.assertIn("crossfeed: Crossfeed after Sound Check, Off", self.loads["on-100"])
        self.assertEqual(cat(WORK, WORK / "on-100.img", "RainbOS/crossfeed.set")[4:8], b"\1\0\0\0")

    def test_the_setting_survives_a_restart(self):
        self.assertIn("crossfeed: Crossfeed after Sound Check, On", self.loads["again"])
        self.assertFalse(changed_pixels(WORK / "again/again.png", WORK / "on-100/on.png"))
        frames = self.song("again")
        self.assertEqual(onset(frames, 1) - onset(frames, 0), DELAY_FRAMES)


if __name__ == "__main__":
    unittest.main(verbosity=2)
