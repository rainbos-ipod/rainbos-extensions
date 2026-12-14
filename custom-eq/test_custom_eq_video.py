#!/usr/bin/env python3
"""End-to-end check of Custom EQ on the iPod Video in rainbow-emu, recorded at the I2S output (ticket 0243).

    RAINBOS_MODEL=ipod-video-5g python3 custom-eq/test_custom_eq_video.py
    RAINBOS_MODEL=ipod-video-5-5g python3 custom-eq/test_custom_eq_video.py

The Video's counterpart of test_custom_eq.py, for the model RAINBOS_MODEL names; it skips for any other.
videotest.py says what it needs. Builds the RainbOS Video core and Custom EQ, and testlib disks whose songs are
sines at -6 dBFS at each band's centre, and boots them several at once:

- set-<hz>: opens Settings > Custom EQ, sets the bands to SETTING with Select, chooses Custom in Settings > EQ, plays
  the first song and records it. Each band plays the design's response at its centre, lowered by the core's
  pre-cut, and nothing clips.
- max-<hz>: the same with every band at its +12 dB maximum, which without the pre-cut clips every tone.
- live: Custom chosen with every band at 0 dB while a 1 kHz song plays, then 60 Hz set to +12 dB from the list while
  the songs play on: the songs after the change play the design's response.
- again: the next boot of the disk set-1000 saved, whose Preferences Apple wrote naming Custom. The list shows the
  setting, Settings > EQ still has Custom chosen, and the song plays at the level set-1000 recorded.
- core, removed: a disk that never had the extension, and the disk set-1000 saved with the extension deleted. Both
  choose Bass Booster in Settings > EQ and play: the screens and the songs are the same.

The RainbOS Video core lowers a preset that boosts by its peak, as the 4G core does (ticket 0242). Everything it
writes goes under build/custom-eq-<model>.
"""

import cmath
import math
import struct
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from videotest import (AFTER_EQ, BOOT, MODEL, RATE, RECORD, ROOT, SONGS, TESTLIB, TO_SETTINGS, TOP,  # noqa: E402
                       WHEEL_PER_ROW, build, cat, changed_pixels, clean, emulate, png_pixels, run,
                       skip_unless_video, to_row, wav_frames)

WORK = ROOT / f"build/custom-eq-{MODEL}"
EXT = "RainbOS/ext/custom-eq.rbx"

# The design, from README.md: five peaking bands one octave wide, at -12 to +12 dB in 3 dB steps.
BANDS_HZ = (60, 250, 1000, 4000, 16000)
STEP_DB = 3
STEPS = 4
OCTAVE_Q = 1 / (2 * math.sinh(math.log(2) / 2))
SETTING = (12, -6, 6, -12, 3)
MAXIMUM = (12,) * 5
LIVE_SETTING = (12, 0, 0, 0, 0)
# testlib's tone: -6 dBFS, its RMS in dB of full scale.
INPUT_RMS_DB = 20 * math.log10(0.5 / math.sqrt(2))
FULL_SCALE = (-32768, 32767)

# Settings > EQ's rows: Off, Acoustic, Bass Booster, Bass Reducer, Classical, then Custom, which sorts by name.
EQ_ROW = 8
BASS_BOOSTER_ROW = 2
CUSTOM_ROW = 5
ROW = to_row(1)
SELECT = "press select\nwait 300ms\n"
TO_CUSTOM_EQ = TO_SETTINGS + to_row(AFTER_EQ)
# From the band list back to Settings, up to its top and down to EQ, then Custom chosen.
TO_EQ = "press menu\nwait 1s\n" + TOP + to_row(EQ_ROW) + "press select\nwait 1s\n"
CHOOSE_CUSTOM = TO_EQ + TOP + to_row(CUSTOM_ROW) + "wait 200ms\nscreenshot eq.png\npress select\nwait 1s\n"
# Settings from the main menu while a song plays, which adds Now Playing at its foot: a turn of 21 there can reach
# Now Playing, 16 reaches Settings. Settings opens again on the row chosen last, so it is turned to its top.
TO_SETTINGS_PLAYING = "turn 16\nwait 500ms\npress select\nwait 1s\n"
# Apple writes iPod_Control\Device\Preferences, the language and the EQ choice with them, a few seconds after a play
# press. A disk saved after that boots to the main menu, with no Language menu.
SAVE_PREFS = "wait 6s\n"
BOOT_SAVED = "wait 6s\n"
# From a list two deep under the main menu: back to it, then Music, Songs and the first song, recorded for 3 s.
PLAY = ("press menu\nwait 1s\npress menu\nwait 1500ms\n" + TOP + "press select\nwait 1s\n" + TOP + SONGS
        + RECORD.replace("wait 1500ms", "wait 3s"))


def presses(gain_db):
    """Select presses that take a band from 0 dB to gain_db: up in steps, from +12 round to -12."""
    return (gain_db // STEP_DB) % (2 * STEPS + 1)


def set_bands(gains):
    return "".join((ROW if i else "") + SELECT * presses(g) for i, g in enumerate(gains))


def peaking_db(centre, gain_db, hz):
    """The gain at hz of one band, from the Audio EQ Cookbook's peaking filter at 44.1 kHz."""
    a = 10 ** (gain_db / 40)
    w = 2 * math.pi * centre / RATE
    alpha = math.sin(w) / (2 * OCTAVE_Q)
    z = cmath.exp(-2j * math.pi * hz / RATE)
    num = (1 + alpha * a) - 2 * math.cos(w) * z + (1 - alpha * a) * z * z
    den = (1 + alpha / a) - 2 * math.cos(w) * z + (1 - alpha / a) * z * z
    return 20 * math.log10(abs(num / den))


def design_db(gains, hz):
    return sum(peaking_db(c, g, hz) for c, g in zip(BANDS_HZ, gains) if g)


def design_peak_db(gains):
    return max(design_db(gains, hz) for hz in range(10, RATE // 2, 5))


def songs(frames, gap=64):
    """The recording cut at each silence of `gap` frames or more: the gaps between songs, and before and after
    Select's click."""
    out, cur, zeros = [], [], 0
    for f in frames:
        if f == (0, 0):
            zeros += 1
            continue
        if zeros >= gap and cur:
            out.append(cur)
            cur = []
        zeros = 0
        cur.append(f)
    if cur:
        out.append(cur)
    return [s for s in out if len(s) > RATE // 4]


def gain_db(frames):
    """The level of the left channel of each song, less its first and last 0.1 s, in dB of testlib's tone."""
    out = []
    for song in songs(frames):
        seg = [f[0] for f in song[RATE // 10:-RATE // 10]]
        out.append(20 * math.log10(math.sqrt(sum(x * x for x in seg) / len(seg)) / 32768) - INPUT_RMS_DB)
    return out


def clipped(frames):
    return sum(1 for f in frames for x in f if x in FULL_SCALE)


def preferences_eq(disk):
    """The EQ preset Apple's Preferences file on a disk names, a counted UTF-16 name at 0x8ea, or None."""
    data = cat(WORK, disk, "iPod_Control/Device/Preferences")
    if not data:
        return None
    (count,) = struct.unpack_from("<H", data, 0x8EA)
    return data[0x8EC:0x8EC + 2 * count].decode("utf-16-le")


class CustomEqOnTheVideo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        skip_unless_video()
        image = build(WORK, (HERE,))
        rbx = f"{EXT}={WORK / 'custom-eq.rbx'}"
        for hz in BANDS_HZ:
            run(TESTLIB, "--tracks", 5, "--tone", hz, "--add", rbx, "--out", WORK / f"tone{hz}.img")
        run(TESTLIB, "--tracks", 5, "--tone", 1000, "--out", WORK / "plain1000.img")
        run(TESTLIB, "--tracks", 60, "--tone", 1000, "--add", rbx, "--out", WORK / "long1000.img")

        set_script = (BOOT + TO_CUSTOM_EQ + "screenshot settings.png\npress select\nwait 1s\nscreenshot flat.png\n"
                      + set_bands(SETTING) + "wait 500ms\nscreenshot set.png\n" + CHOOSE_CUSTOM + PLAY + SAVE_PREFS)
        # Settings > EQ opens on the chosen preset, so it is turned to its top first.
        bass_booster = (BOOT + TO_SETTINGS + to_row(EQ_ROW) + "press select\nwait 1s\n" + TOP
                        + "screenshot eq.png\n" + to_row(BASS_BOOSTER_ROW) + "screenshot bass.png\npress select\n"
                        "wait 1s\n" + PLAY)
        # Custom chosen at 0 dB, 2 s of the songs recorded; then Settings > Custom EQ, 60 Hz up four steps to
        # +12 dB while the songs play on, and 2 s more recorded.
        live = (BOOT + TO_SETTINGS + to_row(EQ_ROW) + "press select\nwait 1s\n" + to_row(CUSTOM_ROW)
                + "press select\nwait 1s\n"
                + PLAY.replace(RECORD.replace("wait 1500ms", "wait 3s"),
                               "press select\nwait 2s\nrecord before.wav\nwait 2s\nrecord-stop\n")
                + "press menu\nwait 1s\n" * 3 + TOP + TO_SETTINGS_PLAYING + TOP + to_row(AFTER_EQ)
                + "screenshot live-settings.png\npress select\nwait 1s\n"
                + SELECT * 4 + "wait 1500ms\nrecord after.wav\nwait 2s\nrecord-stop\n")
        max_script = BOOT + TO_CUSTOM_EQ + "press select\nwait 1s\n" + set_bands(MAXIMUM) + CHOOSE_CUSTOM + PLAY
        runs = {f"set-{hz}": (f"tone{hz}.img", set_script) for hz in BANDS_HZ}
        runs.update({f"max-{hz}": (f"tone{hz}.img", max_script) for hz in BANDS_HZ})
        runs["core"] = ("plain1000.img", bass_booster)
        runs["live"] = ("long1000.img", live)
        cls.logs, cls.loads = emulate(WORK, image, runs)
        cls.prefs = preferences_eq(WORK / "set-1000.img")

        # The disk set-1000 left with the extension deleted: testlib cannot edit the 5.5G's 2048-byte disk, so the same
        # library is built again with the files set-1000 left, but the extension.
        kept = []
        for name in ("iPod_Control/Device/Preferences", "RainbOS/customeq.set"):
            data = cat(WORK, WORK / "set-1000.img", name)
            if data is not None:
                (WORK / Path(name).name).write_bytes(data)
                kept += ["--add", f"{name}={WORK / Path(name).name}"]
        run(TESTLIB, "--tracks", 5, "--tone", 1000, *kept, "--out", WORK / "removed-disk.img")
        again = (BOOT_SAVED + TO_CUSTOM_EQ + "press select\nwait 1s\n" + ROW * 4 + "wait 500ms\nscreenshot again.png\n"
                 + TO_EQ + "screenshot eq.png\n" + PLAY)
        logs, loads = emulate(WORK, image, {"again": ("set-1000.img", again),
                                            "removed": ("removed-disk.img",
                                                        bass_booster.replace(BOOT, BOOT_SAVED, 1))})
        cls.logs.update(logs)
        cls.loads.update(loads)
        cls.recorded = {name: wav_frames(WORK / name / "song.wav")
                        for name in cls.logs if (WORK / name / "song.wav").exists()}

    @classmethod
    def tearDownClass(cls):
        clean(WORK)

    def gain(self, name):
        levels = gain_db(self.recorded[name])
        self.assertTrue(levels, f"{name} recorded no song")
        return levels[0]

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_the_extension_loads_and_takes_its_records_and_its_settings_row(self):
        load = self.loads["set-1000"]
        for line in ("custom-eq: band records after Apple's 55", "custom-eq: Custom EQ after EQ",
                     "menu 0x6016: 1 of 1 item added"):
            self.assertIn(line, load)
        self.assertNotIn("refuse", load)

    def test_the_custom_eq_row_shows_the_arrow_as_the_eq_row_does(self):
        # Custom EQ is highlighted on the last row, 216 to 239, and EQ is the row above, 192 to 215. The arrow is
        # drawn left of the scroll bar, dark on white on EQ's row and white on blue on the highlighted one, each
        # smoothed its own way; so compare the box its strokes fill, to a pixel.
        pixels, _ = png_pixels((WORK / "set-1000" / "settings.png").read_bytes())

        def box(top, dark):
            ink = [(y - top, x) for y in range(top, top + 24) for x in range(280, 306)
                   if (sum(pixels[y][3 * x:3 * x + 3]) < 300 if dark else sum(pixels[y][3 * x:3 * x + 3]) > 700)]
            return [min(y for y, _ in ink), max(y for y, _ in ink), min(x for _, x in ink), max(x for _, x in ink)]

        eq, custom = box(192, True), box(216, False)
        self.assertLess(eq[2], eq[3])
        for a, b in zip(eq, custom):
            self.assertLessEqual(abs(a - b), 1, (eq, custom))

    def test_the_list_changes_only_the_bands_set(self):
        changed = changed_pixels(WORK / "set-1000" / "flat.png", WORK / "set-1000" / "set.png")
        self.assertTrue(changed)
        # Five rows of 24 under the 24-pixel title; the highlight moves to the fifth.
        self.assertTrue(all(24 <= y < 24 + 5 * 24 for y, _ in changed))

    def test_each_band_plays_the_designed_response_lowered_by_the_pre_cut(self):
        cut = max(design_peak_db(SETTING), 0)
        for hz in BANDS_HZ:
            with self.subTest(hz=hz):
                self.assertEqual(clipped(self.recorded[f"set-{hz}"]), 0)
                # The design's response exactly, lowered by its peak and up to 0.2 dB more, as the core cuts.
                self.assertLessEqual(self.gain(f"set-{hz}"), design_db(SETTING, hz) - cut + 0.05)
                self.assertGreaterEqual(self.gain(f"set-{hz}"), design_db(SETTING, hz) - cut - 0.2)

    def test_every_band_at_its_maximum_does_not_clip_a_loud_track(self):
        cut = design_peak_db(MAXIMUM)
        for hz in BANDS_HZ:
            with self.subTest(hz=hz):
                # Without the pre-cut, -6 dBFS at +12 dB clips.
                self.assertGreater(design_db(MAXIMUM, hz) + 20 * math.log10(0.5), 0)
                self.assertEqual(clipped(self.recorded[f"max-{hz}"]), 0)
                self.assertLessEqual(self.gain(f"max-{hz}"), design_db(MAXIMUM, hz) - cut + 0.05)
                self.assertGreaterEqual(self.gain(f"max-{hz}"), design_db(MAXIMUM, hz) - cut - 0.2)

    def test_a_change_applies_to_the_songs_playing(self):
        before = gain_db(wav_frames(WORK / "live" / "before.wav"))
        after = gain_db(wav_frames(WORK / "live" / "after.wav"))
        self.assertTrue(before and after)
        for level in before:
            self.assertAlmostEqual(level, 0, delta=0.05)
        expected = design_db(LIVE_SETTING, 1000) - design_peak_db(LIVE_SETTING)
        for level in after:
            self.assertLessEqual(level, expected + 0.05)
            self.assertGreaterEqual(level, expected - 0.2)

    def test_the_setting_and_the_choice_of_custom_survive_a_restart(self):
        self.assertEqual(self.prefs, "Custom")
        self.assertFalse(changed_pixels(WORK / "again" / "again.png", WORK / "set-1000" / "set.png"))
        self.assertFalse(changed_pixels(WORK / "again" / "eq.png", WORK / "set-1000" / "eq.png"))
        self.assertAlmostEqual(self.gain("again"), self.gain("set-1000"), delta=0.01)

    def test_with_the_extension_removed_the_player_is_the_core_alone(self):
        for shot in ("eq.png", "bass.png"):
            self.assertFalse(changed_pixels(WORK / "removed" / shot, WORK / "core" / shot), shot)
        removed, core = songs(self.recorded["removed"]), songs(self.recorded["core"])
        self.assertTrue(core)
        self.assertEqual(len(removed), len(core))
        n = min(len(removed[0]), len(core[0]))
        self.assertTrue(removed[0][:n] == core[0][:n])
        # Bass Booster played: 1 kHz moves from where a flat preset leaves it.
        self.assertGreater(abs(self.gain("core")), 0.1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
