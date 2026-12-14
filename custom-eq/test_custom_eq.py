#!/usr/bin/env python3
"""End-to-end check of Custom EQ in rainbow-emu, recorded at the I2S output.

    python3 custom-eq/test_custom_eq.py

Builds the core, Custom EQ and a firmware area with the core, and testlib disks whose songs are sines at -6 dBFS at
each band's centre, with the extension. Then it boots them in rainbow-emu at once:

- set-<hz>: opens Settings > Custom EQ, sets the bands to SETTING with Select, chooses Custom in Settings > EQ,
  plays the first song and records it. Each band's level must be what the setting asks for there, less the core's
  pre-cut, and nothing may clip.
- max-<hz>: the same with every band at its +12 dB maximum, which without the pre-cut clips every tone.
- again: the next boot of the disk set-1000 saved, whose Preferences Apple wrote naming Custom about 3 s after the
  play press. The list must show the setting, Settings > EQ must still have Custom chosen, and the first song must
  play the 1 kHz tone at the level set-1000 recorded, with nothing chosen again.
- core-again: the next boot of the disk core saved, R & B chosen with the core alone. Settings > EQ must still
  have R & B chosen, and the song must play as it did.
- removed, core: the disk set-1000 saved with the extension deleted, and a disk that never had it. Both open
  Settings and Settings > EQ, choose R & B and record. The screens and the songs must be the same.

Needs what core/test_e2e.py needs, found the same way by core/paths.py, and a rainbow-emu with `record` (00e3a7c or
later). Everything it writes goes under build/custom-eq.

RAINBOS_MODEL=ipod-mini-2g runs it on the mini 2G (firmware.py, emu_model.py). It needs the core's pre-cut and
core/test_eq.py, which rainbos-mini has from ticket 0229. The mini plays Apple's first filter table, software stages
only, so its R & B differs from the 4G mono's. RAINBOS_MODEL=ipod-4g-color runs it on the 4G Color's RetailOS 1.2.1,
with the Color's own screens; it needs the Color core's lists (ticket 0237).
"""

import cmath
import math
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from firmware import BUILD_EXT, ROOT  # noqa: E402
from paths import EMU, STOCK, TESTLIB  # noqa: E402
from test_e2e import png_pixels, run, screen_rows  # noqa: E402
from test_eq import PRESETS, clipped, frames, level_db, songs  # noqa: E402
from emu_model import COLOR, EMU_ARGS, FOUR_G, NEEDS, SCREEN, build_area  # noqa: E402

WORK = ROOT / "build/custom-eq"
EXT = "RainbOS/ext/custom-eq.rbx"
RATE = 44100
# testlib's tone, a sine at half of full scale, in dB of full scale: the level a band at 0 dB plays.
INPUT_RMS_DB = 20 * math.log10(0.5 / math.sqrt(2))
# In Settings with Custom EQ highlighted at the bottom, the EQ row above it and the Custom EQ row, and the columns
# where Apple draws a row's arrow: rows 18 high on both, the mini's 138 pixels wide.
EQ_ROW = range(92, 110) if FOUR_G else range(74, 92)
CUSTOM_EQ_ROW = range(110, 128) if FOUR_G else range(92, 110)
ARROW = slice(134, 150) if FOUR_G else slice(112, 128)
if COLOR:
    # 22-pixel rows, and three bytes a pixel, RGB, so the arrow's columns, x = 190 to 219, count bytes.
    EQ_ROW, CUSTOM_EQ_ROW, ARROW = range(132, 154), range(154, 176), slice(3 * 190, 3 * 220)

# The design, from README.md: five peaking bands one octave wide, at -12 to +12 dB in 3 dB steps.
BANDS_HZ = (60, 250, 1000, 4000, 16000)
STEP_DB = 3
STEPS = 4
OCTAVE_Q = 1 / (2 * math.sinh(math.log(2) / 2))
SETTING = (12, -6, 6, -12, 3)
MAXIMUM = (12,) * 5
# How far the gain at one band's centre may stray from what the setting asks there, through its neighbours' skirts.
SKIRT_DB = 1.0

# Choose English, then Settings, and go down seven rows to Custom EQ, after EQ.
# The 4G Color reaches its language screen 2 s later and has Settings fourth on its main menu, after Photos.
SETTINGS = "turn 19\n" if COLOR else "turn 14\n"
BOOT = (("wait 12s\n" if COLOR else "wait 10s\n") + "press select\nwait 1s\n" + SETTINGS
        + "wait 300ms\npress select\nwait 1s\n")
# A disk an earlier run saved holds Apple's Preferences with English chosen, so it boots to the main menu: the same
# time, with no press.
BOOT_SAVED = BOOT.replace("press select\nwait 1s\nturn", "wait 1100ms\nturn", 1)
TO_CUSTOM_EQ = "turn 39\nwait 500ms\n"
ROW = "turn 5\nwait 300ms\n"
SELECT = "press select\nwait 300ms\n"
# From the list, back to Settings, up to its top, down to EQ, then Custom, the sixth row; then the main menu, Music,
# Songs, and the first song, recorded from the press. The first turn after Menu can lose up to four positions, so
# each list is turned to its top first and the next turn is long enough either way.
CHOOSE_CUSTOM = ("press menu\nwait 1s\nturn -40\nwait 300ms\nturn 34\nwait 500ms\npress select\nwait 1s\n"
                 + ROW * 5 + "wait 200ms\nscreenshot eq.png\npress select\nwait 1s\n")
PLAY = ("press menu\nwait 1s\npress menu\nwait 1s\nturn -40\nwait 300ms\npress select\nwait 1s\nturn -40\n"
        "wait 300ms\nturn 15\nwait 300ms\npress select\nwait 1s\nrecord out.wav\npress select\nwait 3s\nrecord-stop\n")
# Back from the band list to Settings > EQ, which opens on the chosen preset, without choosing one.
SHOW_EQ = "press menu\nwait 1s\nturn -40\nwait 300ms\nturn 34\nwait 500ms\npress select\nwait 1s\nscreenshot eq.png\n"
# Apple writes iPod_Control\Device\Preferences whole when the disk spins down after a play press reads it, about
# 3 s after the press. The EQ choice is a counted UTF-16 name at file offset 0x8ea.
PREFS = "iPod_Control/Device/Preferences"
PREFS_EQ_NAME = 0x8EA

# Settings, highlighting the row after EQ; then up to its top, down to EQ, and in Settings > EQ down to R & B,
# chosen and played.
RNB = (BOOT + TO_CUSTOM_EQ + "screenshot settings.png\nturn -40\nwait 300ms\nturn 34\nwait 500ms\n"
       "press select\nwait 1s\nscreenshot eq.png\n" + ROW * (PRESETS.index("R & B") + 1)
       + "screenshot rnb.png\npress select\nwait 1s\n" + PLAY)

# Custom chosen with every band at 0 dB and the first song playing, 2 s of it recorded; then back to Settings >
# Custom EQ to set 60 Hz to +12 dB while the songs play on, and 2 s more recorded.
LIVE = (BOOT + "turn 34\nwait 500ms\npress select\nwait 1s\n" + ROW * 5 + "press select\nwait 1s\n"
        + PLAY.replace("record out.wav\npress select\nwait 3s\n", "press select\nwait 2s\nrecord before.wav\nwait 2s\n")
        + "press menu\nwait 1s\n" * 3 + "turn -40\nwait 300ms\n" + SETTINGS + "wait 300ms\npress select\nwait 1s\n"
        "turn -40\nwait 300ms\n" + TO_CUSTOM_EQ + "press select\nwait 1s\n" + SELECT * 4
        + "wait 1500ms\nrecord after.wav\nwait 2s\nrecord-stop\n")
LIVE_SETTING = (12, 0, 0, 0, 0)

# SHA-256 of the screens, recorded from runs whose screenshots were checked by eye: Settings from Shuffle to Custom
# EQ with Custom EQ highlighted; the list with every band at 0 dB; the list after SETTING, with 16 kHz highlighted;
# and Settings > EQ from Off to Custom, Custom highlighted between Classical and Dance.
if COLOR:
    SETTINGS_SCREEN = "92110f23170857274539b0e6ace6bd78d8f7efe48fdf1e0d1fa67724e5c91ed7"
    FLAT_SCREEN = "9c7d36da0f5d483f8c0d6a4034fb6000f24f2d8b067139e8194138170639c877"
    SET_SCREEN = "960c4d1ce30e53f9e5786cb2ed858161bb370e5626b4f0665c8e9cbffc4fc5e4"
    EQ_SCREEN = "af49f010635c4b34af115d371fab2c1331393e8b7f172ded98c8717f4d0c7abb"
elif FOUR_G:
    SETTINGS_SCREEN = "9aa67c74c8e373220364a34101eab5a5c3872ee5e69877f380ca52b4404a7999"
    FLAT_SCREEN = "0747d0f9d1e4833aae31c51dab89b34d6ecc5b754c7ab05e20f404fde1ab0ddd"
    SET_SCREEN = "00a1619089069218973d9d090566e4b3de7345f060c85400c2a5493e8df24344"
    EQ_SCREEN = "785afd3d686e5f60a3f7a0c6f12b62e2d42ec4d92dd13b20d37bd26fd1524773"
else:
    # Five rows: Settings from Repeat to Custom EQ, the list from 60 Hz to 16 kHz, and Settings > EQ from Acoustic
    # to Custom.
    SETTINGS_SCREEN = "517fa8fd0358e79604229f6ee48346c02febb1937f092191ee89d3f03412f4b4"
    FLAT_SCREEN = "0896ae03ea79d1e98802b25da0bdc81c7e190621617b4a2ec889d6f1f6345398"
    SET_SCREEN = "b209e0275650257d4f1a2aa2bc5d1ab4df765e19fd67984573cbbb80a9fd4f5b"
    EQ_SCREEN = "9b7beeb2bee18d66a8ff87bda38ddaa39d7523c625c211c403ed2263792ebfb2"
# R & B at 1 kHz and the core's pre-cut for it, from Apple's records: the 4G mono's second table, as ticket 0048
# measured, and the 4G Color's too, and the mini's first (sdk/apple.ld's apple_eq_filters), filters 40, 41 and 42.
RNB_1K_DB, RNB_CUT_DB = (-1.66, 7.4) if FOUR_G or COLOR else (-1.19, 7.4)


def presses(gain_db):
    """Select presses that take a band from 0 dB to gain_db: up in steps, from +12 round to -12."""
    return (gain_db // STEP_DB) % (2 * STEPS + 1)


def set_bands(gains):
    out = ""
    for i, g in enumerate(gains):
        out += (ROW if i else "") + SELECT * presses(g)
    return out


def peaking_db(centre, gain_db, hz):
    """The gain at hz of one band, from the Audio EQ Cookbook's peaking filter at 44.1 kHz."""
    a = 10 ** (gain_db / 40)
    w = 2 * math.pi * centre / RATE
    alpha = math.sin(w) / (2 * OCTAVE_Q)
    z = cmath.exp(-2j * math.pi * hz / RATE)
    num = (1 + alpha * a) - 2 * math.cos(w) * z + (1 - alpha * a) * z * z
    den = (1 + alpha / a) - 2 * math.cos(w) * z + (1 - alpha / a) * z * z
    return 20 * math.log10(abs(num / den))


def song_levels(wav):
    """The level of the left channel of each whole song in a recording, less its first and last 0.1 s, in dB of
    testlib's tone."""
    out = []
    for song in songs(frames(wav)):
        seg = [f[0] for f in song[RATE // 10:-RATE // 10]]
        if len(seg) > RATE // 4:
            out.append(20 * math.log10(math.sqrt(sum(x * x for x in seg) / len(seg)) / 32768) - INPUT_RMS_DB)
    return out


def design_db(gains, hz):
    return sum(peaking_db(c, g, hz) for c, g in zip(BANDS_HZ, gains) if g)


def design_peak_db(gains):
    return max(design_db(gains, hz) for hz in range(10, RATE // 2, 5))


def preferences_eq(image):
    """The EQ preset Apple's Preferences file on a disk names, or None without the file."""
    r = subprocess.run([str(TESTLIB), "cat", str(image), PREFS], capture_output=True)
    if r.returncode != 0:
        return None
    count = int.from_bytes(r.stdout[PREFS_EQ_NAME:PREFS_EQ_NAME + 2], "little")
    return r.stdout[PREFS_EQ_NAME + 2:PREFS_EQ_NAME + 2 + 2 * count].decode("utf-16-le")


def emulate(area, runs):
    """Boots each run at once, (disk, script) by name. Returns each run's log."""
    procs, logs = {}, {}
    for name, (disk, script) in runs.items():
        (WORK / f"{name}.txt").write_text(script)
        out = WORK / name
        shutil.rmtree(out, ignore_errors=True)
        (WORK / f"{name}.img").unlink(missing_ok=True)
        out.mkdir()
        procs[name] = subprocess.Popen(
            [str(EMU), "--firmware", str(area), "--disk", str(WORK / disk), *EMU_ARGS, "--quiet",
             "--power", "battery", "--script", str(WORK / f"{name}.txt"), "--out", str(out),
             "--save-disk", str(WORK / f"{name}.img")],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for name, p in procs.items():
        output = p.communicate()[0]
        log = WORK / name / "run.log"
        logs[name] = output + (log.read_text() if log.exists() else "")
    return logs


class CustomEqInEmulator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for p in NEEDS:
            if not p.exists():
                raise unittest.SkipTest(f"{p} is missing; see core/test_e2e.py")
        WORK.mkdir(parents=True, exist_ok=True)
        run(sys.executable, *BUILD_EXT, "--stock", STOCK, "--out", WORK, HERE)
        area = build_area(WORK)
        for hz in BANDS_HZ:
            run(TESTLIB, "--tracks", 5, "--tone", hz, "--add", f"{EXT}={WORK / 'custom-eq.rbx'}",
                "--out", WORK / f"tone{hz}.img")
        run(TESTLIB, "--tracks", 5, "--tone", 1000, "--out", WORK / "plain1000.img")
        run(TESTLIB, "--tracks", 60, "--tone", 1000, "--add", f"{EXT}={WORK / 'custom-eq.rbx'}",
            "--out", WORK / "long1000.img")

        # On the 4G Color, EQ highlighted on the last row first, for its arrow.
        to_custom_eq = "turn 34\nwait 500ms\nscreenshot eq-row.png\n" + ROW if COLOR else TO_CUSTOM_EQ
        set_script = (BOOT + to_custom_eq + "screenshot settings.png\npress select\nwait 1s\nscreenshot flat.png\n"
                      + set_bands(SETTING) + "wait 500ms\nscreenshot set.png\n" + CHOOSE_CUSTOM + PLAY)
        max_script = BOOT + TO_CUSTOM_EQ + "press select\nwait 1s\n" + set_bands(MAXIMUM) + CHOOSE_CUSTOM + PLAY
        runs = {f"set-{hz}": (f"tone{hz}.img", set_script) for hz in BANDS_HZ}
        runs.update({f"max-{hz}": (f"tone{hz}.img", max_script) for hz in BANDS_HZ})
        runs["core"] = ("plain1000.img", RNB)
        runs["live"] = ("long1000.img", LIVE)
        cls.logs = emulate(area, runs)

        shutil.copy(WORK / "set-1000.img", WORK / "removed-disk.img")
        run(TESTLIB, "rm", WORK / "removed-disk.img", EXT)
        again = (BOOT_SAVED + TO_CUSTOM_EQ + "press select\nwait 1s\n" + ROW * 4 + "wait 500ms\nscreenshot again.png\n"
                 + SHOW_EQ + PLAY)
        cls.logs.update(emulate(area, {"again": ("set-1000.img", again),
                                       "core-again": ("core.img", BOOT_SAVED + "turn 34\nwait 500ms\npress select\nwait 1s\n"
                                                     "screenshot eq.png\n" + PLAY),
                                       "removed": ("removed-disk.img", RNB.replace(BOOT, BOOT_SAVED, 1))}))
        cls.gain = {name: level_db(frames(WORK / name / "out.wav")) - INPUT_RMS_DB
                    for name in cls.logs if (WORK / name / "out.wav").exists()}

    def screen(self, name, shot):
        return screen_rows((WORK / name / shot).read_bytes(), SCREEN)

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_settings_has_custom_eq_and_its_list_shows_and_changes_each_band(self):
        self.assertEqual(self.screen("set-1000", "settings.png"), SETTINGS_SCREEN)
        self.assertEqual(self.screen("set-1000", "flat.png"), FLAT_SCREEN)
        self.assertEqual(self.screen("set-1000", "set.png"), SET_SCREEN)
        self.assertEqual(self.screen("set-1000", "eq.png"), EQ_SCREEN)

    def test_the_custom_eq_row_shows_the_arrow_as_the_eq_row_does(self):
        pixels = png_pixels((WORK / "set-1000" / "settings.png").read_bytes())
        if COLOR:
            # Highlighted, the Custom EQ row draws the same arrow as the EQ row does highlighted at the same place,
            # the screen's last row, before the list scrolls.
            eq_row = png_pixels((WORK / "set-1000" / "eq-row.png").read_bytes())
            custom = [pixels[y][ARROW] for y in CUSTOM_EQ_ROW]
            self.assertEqual(custom, [eq_row[y][ARROW] for y in CUSTOM_EQ_ROW])
            self.assertNotEqual(custom, [pixels[y][ARROW] for y in EQ_ROW])
            return
        # Highlighted, the Custom EQ row draws white on black what the EQ row above draws black on white.
        eq = [bytes(255 - v for v in pixels[y][ARROW]) for y in EQ_ROW]
        custom = [pixels[y][ARROW] for y in CUSTOM_EQ_ROW]
        self.assertIn(0, b"".join(pixels[y][ARROW] for y in EQ_ROW))
        self.assertEqual(custom, eq)

    def test_each_band_plays_at_the_level_the_setting_asks_for(self):
        cut = max(design_peak_db(SETTING), 0)
        for hz, asked in zip(BANDS_HZ, SETTING):
            with self.subTest(hz=hz):
                gain = self.gain[f"set-{hz}"]
                self.assertEqual(clipped(frames(WORK / f"set-{hz}" / "out.wav")), 0)
                # What the band asked for, through its neighbours' skirts, lowered by the pre-cut.
                self.assertAlmostEqual(gain + cut, asked, delta=SKIRT_DB)
                # The design's response exactly, lowered by its peak and up to 0.2 dB more, as the core cuts.
                self.assertLessEqual(gain, design_db(SETTING, hz) - cut + 0.05)
                self.assertGreaterEqual(gain, design_db(SETTING, hz) - cut - 0.2)

    def test_every_band_at_its_maximum_does_not_clip_a_loud_track(self):
        cut = design_peak_db(MAXIMUM)
        for hz in BANDS_HZ:
            with self.subTest(hz=hz):
                # Without the pre-cut, -6 dBFS at +12 dB clips.
                self.assertGreater(design_db(MAXIMUM, hz) + 20 * math.log10(0.5), 0)
                self.assertEqual(clipped(frames(WORK / f"max-{hz}" / "out.wav")), 0)
                self.assertLessEqual(self.gain[f"max-{hz}"], design_db(MAXIMUM, hz) - cut + 0.05)
                self.assertGreaterEqual(self.gain[f"max-{hz}"], design_db(MAXIMUM, hz) - cut - 0.2)

    def test_a_change_applies_to_the_songs_playing(self):
        before, after = song_levels(WORK / "live" / "before.wav"), song_levels(WORK / "live" / "after.wav")
        self.assertTrue(before and after)
        expected = design_db(LIVE_SETTING, 1000) - design_peak_db(LIVE_SETTING)
        for level in before:
            self.assertAlmostEqual(level, 0, delta=0.01)
        for level in after:
            self.assertLessEqual(level, expected + 0.05)
            self.assertGreaterEqual(level, expected - 0.2)

    def test_the_setting_and_the_choice_of_custom_survive_a_restart(self):
        self.assertEqual(preferences_eq(WORK / "set-1000.img"), "Custom")
        self.assertEqual(self.screen("again", "again.png"), self.screen("set-1000", "set.png"))
        self.assertEqual(self.screen("again", "eq.png"), EQ_SCREEN)
        self.assertAlmostEqual(self.gain["again"], self.gain["set-1000"], delta=0.01)

    def test_apples_own_preset_survives_a_restart(self):
        self.assertEqual(preferences_eq(WORK / "core.img"), "R & B")
        self.assertEqual(self.screen("core-again", "eq.png"), self.screen("core", "rnb.png"))
        self.assertAlmostEqual(self.gain["core-again"], self.gain["core"], delta=0.01)

    def test_with_the_extension_removed_the_player_is_the_core_alone(self):
        for shot in ("settings.png", "eq.png"):
            self.assertEqual(self.screen("removed", shot), self.screen("core", shot), shot)
        removed, core = songs(frames(WORK / "removed" / "out.wav")), songs(frames(WORK / "core" / "out.wav"))
        self.assertGreaterEqual(len(core), 2)
        self.assertEqual(len(removed), len(core))
        for i, (r, c) in enumerate(zip(removed, core)):
            n = min(len(r), len(c)) if i == len(core) - 1 else max(len(r), len(c))
            self.assertTrue(r[:n] == c[:n], f"song {i + 1} differs")
        # R & B played: 1 kHz at -1.66 dB on the 4G mono, -1.19 dB on the mini, lowered by the core's 7.4 dB pre-cut.
        self.assertAlmostEqual(self.gain["core"], RNB_1K_DB - RNB_CUT_DB, delta=0.3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
