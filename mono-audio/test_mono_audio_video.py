#!/usr/bin/env python3
"""End-to-end check of Mono Audio on the iPod Video in rainbow-emu (ticket 0243).

    RAINBOS_MODEL=ipod-video-5g python3 mono-audio/test_mono_audio_video.py
    RAINBOS_MODEL=ipod-video-5-5g python3 mono-audio/test_mono_audio_video.py

The Video's counterpart of test_mono_audio.py, for the model RAINBOS_MODEL names; it skips for any other.
videotest.py says what it needs. Builds the RainbOS Video core, Mono Audio and Crossfeed, and boots them several times
at once on testlib libraries whose songs are a 1 kHz sine in the left channel only, recording the I2S output:

- on: turns Mono Audio on in Settings, plays the first song: each frame is the mean of the two channels as they play
  with Mono Audio off, rounded down, in both channels.
- again: boots the disk on left, shows Mono Audio On in Settings, and plays the song in mono.
- off, none, stock: Mono Audio left off, no extension, and Apple's firmware: the same, sample for sample.
- both-mono, both-cross: Crossfeed and Mono Audio together. Both on plays Mono Audio's output alone; Crossfeed alone
  on puts the left channel in the right 13 frames late.

test_mono_audio.py's instruction count needs ticket 0048's audio-probe, which runs the 4G mono only, so it is not
here. Everything it writes goes under build/mono-audio-<model>.
"""

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from videotest import (AFTER_SOUND_CHECK, BOOT, LAST_ROW, MODEL, PLAY, PLAY_FROM_BOOT, ROOT, TESTLIB,  # noqa: E402
                       TO_SETTINGS, TOGGLE, VALUE_COLUMNS, build, cat, changed_pixels, clean, emulate, onset, run,
                       same_start, skip_unless_video, to_row, tone, wav_frames)

WORK = ROOT / f"build/mono-audio-{MODEL}"
DELAY_FRAMES = 13
TO_SETTING = TO_SETTINGS + to_row(AFTER_SOUND_CHECK)
NEXT_ROW = to_row(1)


def mono(frames):
    """Mono Audio's arithmetic: each channel the mean of both, rounded down."""
    return [((left + right) >> 1, (left + right) >> 1) for left, right in frames]


class MonoAudioOnTheVideo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        skip_unless_video()
        image = build(WORK, (HERE, HERE.parent / "crossfeed"))
        mono_rbx = f"RainbOS/ext/mono-audio.rbx={WORK / 'mono-audio.rbx'}"
        cross_rbx = f"RainbOS/ext/crossfeed.rbx={WORK / 'crossfeed.rbx'}"
        tone = ("--tracks", 10, "--tone", 1000, "--left-only")
        run(TESTLIB, *tone, "--add", mono_rbx, "--out", WORK / "left.img")
        run(TESTLIB, *tone, "--out", WORK / "plain.img")
        # Crossfeed first, so it loads first and its item comes first after Sound Check, with Mono Audio after it.
        run(TESTLIB, *tone, "--add", cross_rbx, "--add", mono_rbx, "--out", WORK / "both.img")
        cls.logs, cls.loads = emulate(WORK, image, {
            "on": ("left.img", BOOT + TO_SETTING + "screenshot off.png\n" + TOGGLE + "screenshot on.png\n" + PLAY),
            "off": ("left.img", BOOT + PLAY_FROM_BOOT),
            "none": ("plain.img", BOOT + PLAY_FROM_BOOT),
            "stock": ("plain.img", BOOT + PLAY_FROM_BOOT),
            "both-mono": ("both.img", BOOT + TO_SETTING + TOGGLE + NEXT_ROW + "screenshot both.png\n" + TOGGLE
                          + PLAY),
            "both-cross": ("both.img", BOOT + TO_SETTING + TOGGLE + PLAY)})
        logs, loads = emulate(WORK, image, {"again": ("on.img", BOOT + TO_SETTING + "screenshot again.png\n" + PLAY)})
        cls.logs.update(logs)
        cls.loads.update(loads)

    @classmethod
    def tearDownClass(cls):
        clean(WORK)

    def song(self, name):
        return wav_frames(WORK / name / "song.wav")

    def setting(self, name, file):
        data = cat(WORK, WORK / f"{name}.img", f"RainbOS/{file}")
        return data[4:8] if data else None

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_a_left_only_tone_plays_at_half_amplitude_in_both_channels(self):
        dry, wet = same_start(tone(self.song("off")), tone(self.song("on")))
        self.assertGreater(len(dry), 44100 // 2)
        self.assertTrue(all(right == 0 for _, right in dry), "the tone is in the left channel only")
        self.assertTrue(wet == mono(dry), "each frame is the mean of the two channels, rounded down")
        self.assertTrue(all(left == right for left, right in wet))
        self.assertEqual(max(left for left, _ in wet), max(left for left, _ in dry) >> 1)
        self.assertEqual(min(left for left, _ in wet), min(left for left, _ in dry) >> 1)

    def test_off_and_without_the_extension_the_output_is_stock_sample_for_sample(self):
        for name in ("off", "none"):
            with self.subTest(name):
                ours, stock = same_start(tone(self.song(name)), tone(self.song("stock")))
                self.assertGreater(len(stock), 44100 // 2)
                self.assertEqual(ours, stock)

    def test_the_setting_shows_its_value_and_only_its_value_changes(self):
        changed = changed_pixels(WORK / "on/off.png", WORK / "on/on.png")
        self.assertTrue(changed)
        self.assertTrue(all(y in LAST_ROW and x in VALUE_COLUMNS for y, x in changed), sorted(changed)[:5])
        self.assertIn("mono-audio: Mono Audio after Sound Check, Off", self.loads["on"])
        self.assertEqual(self.setting("on", "mono.set"), b"\1\0\0\0")

    def test_the_setting_survives_a_restart(self):
        self.assertIn("mono-audio: Mono Audio after Sound Check, On", self.loads["again"])
        self.assertFalse(changed_pixels(WORK / "again/again.png", WORK / "on/on.png"))
        dry, wet = same_start(tone(self.song("off")), tone(self.song("again")))
        self.assertTrue(wet == mono(dry))

    def test_crossfeed_and_mono_audio_load_together(self):
        for name in ("both-mono", "both-cross"):
            load = self.loads[name]
            self.assertNotIn("refuse", load, name)
            self.assertIn("load crossfeed.rbx", load, name)
            self.assertIn("load mono-audio.rbx", load, name)

    def test_with_both_on_the_output_is_mono_alone(self):
        self.assertEqual(self.setting("both-mono", "crossfeed.set"), b"\1\0\0\0")
        self.assertEqual(self.setting("both-mono", "mono.set"), b"\1\0\0\0")
        dry, wet = same_start(tone(self.song("off")), tone(self.song("both-mono")))
        self.assertTrue(wet == mono(dry), "Mono Audio ends the chain before Crossfeed")

    def test_with_crossfeed_alone_on_crossfeed_still_works(self):
        played = tone(self.song("both-cross"))
        self.assertEqual(onset(played, 1) - onset(played, 0), DELAY_FRAMES)
        self.assertNotEqual(played, tone(self.song("off")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
