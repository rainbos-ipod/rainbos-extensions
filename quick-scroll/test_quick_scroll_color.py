#!/usr/bin/env python3
"""End-to-end check of the Quick Scroll extension on the 4G Color, in rainbow-emu --model color.

    python3 quick-scroll/test_quick_scroll_color.py

The 4G Color's suite: test_quick_scroll.py is the 4G mono's, whose probe extension reads 3.1.1's fast RAM. This one
builds rainbos-color's core and Quick Scroll for ipod-4g-color, the area with rainbos-color's core/area.py, and a
600-track testlib disk, and boots three runs at once with the same inputs: quick (Quick Scroll on the core), bare (the
core alone) and stock (Apple's firmware). Each opens Songs, nudges it one row slowly, spins it fast for 1.2 s and
twice more, steps on four positions, waits past letter mode's 600 ms, then goes back and spins Artists, seven rows,
fast. The test looks for the letter's box, a 40-pixel square with a black border, in the screenshots.

Needs rainbos-color (RAINBOS_COLOR_FIRMWARE, else beside this repository), Apple's Firmware-11.4.2.1, rainbow-emu
and testlib, found as rainbos-color's core/test_e2e.py finds them, and rainbos-tools with RAINBOS_MODEL_<ID> in
build_ext.py's header. Everything it writes goes under build/quick-scroll-color.
"""

import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

os.environ["RAINBOS_MODEL"] = "ipod-4g-color"
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from firmware import BUILD_EXT, ROOT  # noqa: E402
from paths import EMU, STOCK, TESTLIB  # noqa: E402
from test_e2e import png_pixels, run, screen_rows  # noqa: E402
import emu_model  # noqa: E402

WORK = ROOT / "build/quick-scroll-color"
TRACKS = 600
BODY = range(22, 176)
# The box: BOX pixels square, its border BORDER pixels of black.
BOX = 40

# Choose English, then Music, and spend the wheel's first four positions; Songs is Music's fourth row.
SONGS = ("wait 12s\npress select\nwait 1s\npress select\nwait 1s\nturn 4\nwait 300ms\nturn 15\nwait 500ms\n"
         "press select\nwait 2s\n")
# One row slowly; then four positions an event every 10 ms, 1.2 s and more, past Apple's third doubling.
SCRIPT = (SONGS + "screenshot songs.png\nturn 5\nwait 500ms\nscreenshot slow.png\n"
          + "turn 400 4 10ms\nscreenshot spin1.png\nturn 400 4 10ms\nscreenshot spin2.png\n"
          + "turn 400 4 10ms\nscreenshot spin.png\nturn 4 4\nwait 100ms\nscreenshot step.png\n"
          + "wait 1500ms\nscreenshot after.png\n"
          # Back to Music and up to Artists, its second row, which has 7 artists and All: too few for letters.
          + "press menu\nwait 1500ms\nturn -40\nwait 500ms\nturn 9\nwait 500ms\npress select\nwait 2s\n"
          + "turn 80 4 10ms\nturn 80 4 10ms\nturn 80 4 10ms\nscreenshot artists.png\nwait 1s\n")


def has_box(png):
    """Whether a screen shows the letter's box: a row of at least BOX - 2 black pixels, and the same row BOX - 1
    rows lower, both starting at one column."""
    pixels = png_pixels(png)
    runs = {}
    for y in BODY:
        row, x = pixels[y], 0
        while x < len(row) // 3:
            if row[3 * x:3 * x + 3] == b"\0\0\0":
                start = x
                while x < len(row) // 3 and row[3 * x:3 * x + 3] == b"\0\0\0":
                    x += 1
                if x - start >= BOX - 2:
                    runs.setdefault(y, set()).add(start)
            x += 1
    return any(start in runs.get(y + BOX - 1, ()) for y, starts in runs.items() for start in starts)


class QuickScrollOnTheColor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for p in emu_model.NEEDS:
            if not p.exists():
                raise unittest.SkipTest(f"{p} is missing; see rainbos-color's core/test_e2e.py")
        WORK.mkdir(parents=True, exist_ok=True)
        area = emu_model.build_area(WORK)
        run(sys.executable, *BUILD_EXT, "--stock", STOCK, "--out", WORK, HERE)
        for name, exts in (("quick", ("quick-scroll",)), ("none", ())):
            run(TESTLIB, "--tracks", TRACKS, *(a for n in exts for a in ("--add", f"RainbOS/ext/{n}.rbx={WORK / n}.rbx")),
                "--out", WORK / f"disk-{name}.img")

        def start(name, disk, firmware):
            (WORK / f"{name}.txt").write_text(SCRIPT)
            out = WORK / name
            shutil.rmtree(out, ignore_errors=True)
            (WORK / f"{name}.img").unlink(missing_ok=True)
            out.mkdir()
            return subprocess.Popen(
                [str(EMU), "--firmware", str(firmware), "--disk", str(WORK / f"disk-{disk}.img"), *emu_model.EMU_ARGS,
                 "--quiet", "--power", "battery", "--script", str(WORK / f"{name}.txt"), "--out", str(out),
                 "--save-disk", str(WORK / f"{name}.img")],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

        runs = {"quick": ("quick", area), "bare": ("none", area), "stock": ("none", STOCK)}
        procs = {name: start(name, *args) for name, args in runs.items()}
        cls.logs = {}
        for name, p in procs.items():
            output = p.communicate()[0]
            log = WORK / name / "run.log"
            cls.logs[name] = output + (log.read_text() if log.exists() else "")
        r = subprocess.run([str(TESTLIB), "cat", str(WORK / "quick.img"), "RainbOS/load.txt"], capture_output=True,
                           text=True)
        cls.load = r.stdout if r.returncode == 0 else ""

    def shot(self, name, shot):
        return (WORK / name / shot).read_bytes()

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_the_extension_loads_and_hooks_the_list_wheel(self):
        self.assertIn("quick-scroll: fast spins in Songs, Artists, Albums, Genres and Composers jump by letter",
                      self.load)
        self.assertIn("hook list_wheel at 0x91f44", self.load)

    def test_a_slow_turn_scrolls_as_on_stock(self):
        for shot in ("songs.png", "slow.png"):
            with self.subTest(shot):
                self.assertEqual(screen_rows(self.shot("quick", shot), BODY), screen_rows(self.shot("bare", shot), BODY))
                self.assertEqual(screen_rows(self.shot("bare", shot), BODY), screen_rows(self.shot("stock", shot), BODY))
        self.assertFalse(has_box(self.shot("quick", "slow.png")))

    def test_a_fast_spin_shows_the_letter_and_steps_by_letter(self):
        self.assertTrue(has_box(self.shot("quick", "spin.png")))
        self.assertTrue(has_box(self.shot("quick", "step.png")))
        for name in ("bare", "stock"):
            for shot in ("spin1.png", "spin2.png", "spin.png", "step.png"):
                with self.subTest(name=name, shot=shot):
                    self.assertFalse(has_box(self.shot(name, shot)))

    def test_letter_mode_ends_after_the_wheel_stops(self):
        self.assertTrue(has_box(self.shot("quick", "step.png")))
        self.assertFalse(has_box(self.shot("quick", "after.png")))

    def test_a_short_list_spins_as_on_stock(self):
        self.assertFalse(has_box(self.shot("quick", "artists.png")))
        self.assertEqual(screen_rows(self.shot("quick", "artists.png"), BODY),
                         screen_rows(self.shot("bare", "artists.png"), BODY))


if __name__ == "__main__":
    unittest.main(verbosity=2)
