#!/usr/bin/env python3
"""End-to-end check of the Crossfeed extension on the 3G, in rainbow-emu --model 3g (ticket 0250).

    python3 crossfeed/test_crossfeed_3g.py

Builds RainbOS 3G's core and Crossfeed against rainbos-3g, and a firmware area with the core, then boots it several
times at once and records what the I2S output plays. 2.3 runs its output worker, and so the core's audio stages, on
the COP. The checks are the 4G suite's:

- on-100, on-2205: songs that are a sine in the left channel only. Each turns Crossfeed on in Settings and plays a
  song. The right channel must carry the left at the designed delay and level, and less of it at 2,205 Hz.
- again: boots the disk on-100 left, whose Settings must show Crossfeed On, and plays with the crossfeed applied.
- off, stock: the 100 Hz library with Crossfeed left off, and on Apple's 2.3: the same sample for sample, but for the
  frames the core's WAV fix adds at a song's end.
- both-on, both-off: a 1 kHz sine in both channels. With off and on-100 they check that a song plays the design's
  arithmetic, worked here in Python, sample for sample.
- cost-on, cost-off: rainbos-3g's audio probe counts the COP's instructions over 5 s of a 20 s stereo tone;
  Crossfeed may add at most 36 a frame.
- mp3-320-on, mp3-320-off, aac-256-on, aac-256-off: ticket 0048's test music at the highest bit rates measured
  there, recorded for 5 s from 2 s into the song. The output must play every frame with Crossfeed on.

Needs what rainbos-3g's core/test_e2e.py needs. The cost part needs rainbos-3g's audio probe, and the MP3 and AAC part
ffmpeg, lame, afconvert and rainbos-4g's ticket 0048 audio-probe, whose mkimg builds the libraries; each is skipped
without them. Everything it writes goes under build/crossfeed-3g.
"""

import math
import os
import shutil
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from audio_3g import (AFTER_SOUND_CHECK, BOOT, BOTTOM_ROW, MEASURE, PLAY, PLAY_FROM_BOOT, PROBE, RATE, ROOT,  # noqa: E402
                      SCREEN, TESTLIB, TO_SETTINGS, TOGGLE, VALUE_COLUMNS, build, emulate, measure, onset, run,
                      segments, wav_frames)
from test_e2e import png_pixels, screen_rows  # noqa: E402

WORK = ROOT / "build/crossfeed-3g"
# rainbos-4g's ticket 0048 probe, whose mkimg builds a library whose songs are one encoded file.
MKIMG = Path(os.environ.get("RAINBOW_AUDIO_PROBE", ROOT.parent / "rainbos-4g/research/0048-audio-path/probe/target/"
                            "release/audio-probe"))

# The design, from README.md: the opposite channel, delayed 13 frames, low-passed by a one-pole filter at 700 Hz,
# 4.5 dB below the direct path at low frequencies; the direct path is -4.06 dB.
DELAY_FRAMES = 13
CROSS_DB = -4.5
CUTOFF_HZ = 700
DIRECT_DB = -4.06
TONE_PEAK = 16384
WAV_SLOT_FRAMES = 1152
TO_SETTING = TO_SETTINGS + AFTER_SOUND_CHECK


def level_db(frames, channel, start, count):
    """The RMS of a channel over count frames from start, in dB relative to testlib's tone."""
    rms = math.sqrt(sum(f[channel] ** 2 for f in frames[start:start + count]) / count)
    return 20 * math.log10(rms / (TONE_PEAK / math.sqrt(2)))


def one_pole_db(hz):
    """The gain of a one-pole low-pass at CUTOFF_HZ, its pole at exp(-2 pi fc / fs)."""
    a = 1 - math.exp(-2 * math.pi * CUTOFF_HZ / RATE)
    w = 2 * math.pi * hz / RATE
    return 20 * math.log10(a / abs(1 - (1 - a) * complex(math.cos(w), -math.sin(w))))


def crossfeed_model(frames):
    """README.md's arithmetic, frame by frame from silence, as the 4G suite works it."""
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
    if not getattr(build_area, "area", None):
        build_area.area = build(WORK, HERE)
    return build_area.area


class CrossfeedOn3G(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.area = build_area()
        rbx = f"RainbOS/ext/crossfeed.rbx={WORK / 'crossfeed.rbx'}"
        for hz in (100, 2205):
            run(TESTLIB, "--tracks", 10, "--tone", hz, "--left-only", "--add", rbx, "--out", WORK / f"left{hz}.img")
        run(TESTLIB, "--tracks", 10, "--tone", 1000, "--add", rbx, "--out", WORK / "both1000.img")
        cls.logs, cls.loads = emulate(WORK, cls.area, {
            "on-100": ("left100.img", BOOT + TO_SETTING + "screenshot off.png\n" + TOGGLE + "screenshot on.png\n"
                       + PLAY),
            "on-2205": ("left2205.img", BOOT + TO_SETTING + TOGGLE + PLAY),
            "off": ("left100.img", BOOT + PLAY_FROM_BOOT),
            "both-on": ("both1000.img", BOOT + TO_SETTING + TOGGLE + PLAY),
            "both-off": ("both1000.img", BOOT + PLAY_FROM_BOOT),
            "stock": ("left100.img", BOOT + PLAY_FROM_BOOT)})
        logs, loads = emulate(WORK, cls.area, {"again": ("on-100.img", BOOT + TO_SETTING + "screenshot again.png\n"
                                                         + PLAY)})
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
        start, count = left + RATE // 10, RATE // 2
        self.assertAlmostEqual(level_db(frames, 0, start, count), DIRECT_DB, delta=0.05)
        self.assertAlmostEqual(level_db(frames, 1, start, count) - level_db(frames, 0, start, count),
                               CROSS_DB + one_pole_db(100), delta=0.05)

    def test_each_song_plays_the_designed_arithmetic_sample_for_sample(self):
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
        off, stock = segments(self.song("off")), segments(self.song("stock"))
        self.assertGreaterEqual(len(stock), 2)
        self.assertGreaterEqual(len(off), 2)
        self.assertEqual(off[0][:len(stock[0])], stock[0])
        self.assertTrue(0 <= len(off[0]) - len(stock[0]) <= WAV_SLOT_FRAMES)
        n = min(len(off[1]), len(stock[1]))
        self.assertEqual(off[1][:n], stock[1][:n])
        self.assertTrue(all(f[1] == 0 for f in self.song("off")))

    def test_the_setting_shows_its_value_and_only_its_value_changes(self):
        off, on = (png_pixels((WORK / "on-100" / shot).read_bytes()) for shot in ("off.png", "on.png"))
        changed = {(y, x) for y in SCREEN for x in range(len(off[y])) if off[y][x] != on[y][x]}
        self.assertTrue(changed)
        self.assertTrue(all(y in BOTTOM_ROW and x in VALUE_COLUMNS for y, x in changed))
        self.assertIn("crossfeed: Crossfeed after Sound Check, Off", self.loads["on-100"])

    def test_the_setting_survives_a_restart(self):
        self.assertIn("crossfeed: Crossfeed after Sound Check, On", self.loads["again"])
        self.assertEqual(screen_rows((WORK / "again" / "again.png").read_bytes(), SCREEN),
                         screen_rows((WORK / "on-100" / "on.png").read_bytes(), SCREEN))
        frames = self.song("again")
        self.assertEqual(onset(frames, 1) - onset(frames, 0), DELAY_FRAMES)


# Ticket 0048's test music: 20 s of pink noise and two tones at about -6 dBFS, MP3 at 320 kb/s (LAME) and AAC at
# 256 kb/s (Apple's encoder).
MUSIC = ("-f lavfi -i anoisesrc=color=pink:amplitude=0.35:seed=7:duration=20,aformat=channel_layouts=stereo "
         "-f lavfi -i sine=frequency=220:duration=20 -f lavfi -i sine=frequency=1760:duration=20 "
         "-filter_complex [0][1][2]amix=inputs=3:normalize=0,volume=0.9 -ar 44100 -c:a pcm_s16le")
SONG_MS = 20000
RECORD_S = 5
DECODE_ON = (BOOT + TO_SETTING + TOGGLE + PLAY.replace("record song.wav\n", "").replace(
    "wait 2500ms\nrecord-stop\n", f"wait 2s\nrecord song.wav\nwait {RECORD_S}s\nrecord-stop\n"))
DECODE_OFF = (BOOT + PLAY_FROM_BOOT.replace("record song.wav\n", "").replace(
    "wait 2500ms\nrecord-stop\n", f"wait 2s\nrecord song.wav\nwait {RECORD_S}s\nrecord-stop\n"))


class CrossfeedOnMp3AndAacOn3G(unittest.TestCase):
    """MP3 at 320 kb/s and AAC at 256 kb/s play with Crossfeed on and the I2S output never runs dry."""

    @classmethod
    def setUpClass(cls):
        if not MKIMG.exists() or not all(shutil.which(t) for t in ("ffmpeg", "lame", "afconvert")):
            raise unittest.SkipTest("needs ffmpeg, lame, afconvert and rainbos-4g's ticket 0048 audio-probe")
        cls.area = build_area()
        media = WORK / "media"
        media.mkdir(exist_ok=True)
        wav = media / "music.wav"
        run("ffmpeg", "-loglevel", "error", "-y", *MUSIC.split(), wav)
        run("lame", "--quiet", "-b", 320, wav, media / "music320.mp3")
        run("afconvert", "-f", "m4af", "-d", "aac", "-b", 256000, wav, media / "music256.m4a")
        rbx = f"RainbOS/ext/crossfeed.rbx={WORK / 'crossfeed.rbx'}"
        run(MKIMG, "mkimg", "--kind", "mp3", "--audio", media / "music320.mp3", "--ms", SONG_MS, "--add", rbx,
            "--out", WORK / "mp3-320.img")
        run(MKIMG, "mkimg", "--kind", "m4a", "--audio", media / "music256.m4a", "--ms", SONG_MS, "--add", rbx,
            "--out", WORK / "aac-256.img")
        cls.logs, cls.loads = emulate(WORK, cls.area, {
            f"{kind}-{mode}": (f"{kind}.img", script)
            for kind in ("mp3-320", "aac-256") for mode, script in (("on", DECODE_ON), ("off", DECODE_OFF))})

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_the_output_plays_every_frame_with_crossfeed_on(self):
        for kind in ("mp3-320", "aac-256"):
            with self.subTest(kind):
                on, off = (wav_frames(WORK / f"{kind}-{mode}" / "song.wav") for mode in ("on", "off"))
                self.assertIn("crossfeed: Crossfeed after Sound Check, Off", self.loads[f"{kind}-on"])
                self.assertEqual(len(on), RECORD_S * RATE)
                self.assertEqual(len(off), RECORD_S * RATE)
                self.assertNotEqual(on, off)
                self.assertTrue(any(f != (0, 0) for f in on))


# The most Crossfeed may add, in COP instructions a second at 44.1 kHz: 36 a frame, as on the 4G.
MAX_COST = 36 * RATE


class CrossfeedCostOn3G(unittest.TestCase):
    """What Crossfeed adds to the COP's instructions, counted by rainbos-3g's probe on a 20 s stereo tone."""

    @classmethod
    def setUpClass(cls):
        if not PROBE.exists():
            raise unittest.SkipTest(f"needs rainbos-3g's audio probe, {PROBE} (cd research/0250-audio-path/probe "
                                    "&& cargo build --release)")
        area = build_area()
        disk = WORK / "long1000.img"
        run(TESTLIB, "--tracks", 3, "--tone", 1000, "--seconds", 20,
            "--add", f"RainbOS/ext/crossfeed.rbx={WORK / 'crossfeed.rbx'}", "--out", disk)
        cls.cost = {mode: measure(WORK, area, disk, f"cost-{mode}", MEASURE.format(toggle=toggle))
                    for mode, toggle in (("on", "press:select "), ("off", ""))}
        on, off = cls.cost["on"][0]["Cop"], cls.cost["off"][0]["Cop"]
        print(f"crossfeed adds {(on - off) / 1e6:.2f} M COP instructions/s, {(on - off) / RATE:.1f} a frame",
              file=sys.stderr)

    def test_the_output_plays_every_frame(self):
        self.assertEqual({mode: frames for mode, (_, frames) in self.cost.items()}, {"on": 5 * RATE, "off": 5 * RATE})

    def test_crossfeed_costs_at_most_36_cop_instructions_a_frame(self):
        added = self.cost["on"][0]["Cop"] - self.cost["off"][0]["Cop"]
        self.assertLess(added, MAX_COST)
        self.assertGreater(added, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
