#!/usr/bin/env python3
"""End-to-end check of the Hold Menu extension on the 4G Color, in rainbow-emu --model color.

    python3 hold-menu/test_hold_menu_color.py

The 4G Color's suite: test_hold_menu.py is the 4G mono's. It builds rainbos-color's core and Hold Menu for the Color,
the area with rainbos-color's core/area.py, and boots it eight times at once on 100-track testlib disks:

- music, now-playing, settings: a disk with Hold Menu. Each opens a place four, three and two screens deep (every
  song under Music, Artists; Now Playing from Music, Songs; Settings, About) and holds Menu there. music and settings
  then tour the main menu: Music, Extras and Settings and the first item of each.
- the same three names with -pressed: the same inputs, with Menu pressed back to the main menu instead of held. The
  held runs must land on the same screens and tour them the same, and only they unwind the screen history through
  1.2.1's unwind, 0xc4ab0 (3.1.1's 0xaad88).
- control: no extension, Menu held deep in Music, then pressed. stock: the same on Apple's firmware.

Needs rainbos-color (RAINBOS_COLOR_FIRMWARE, else beside this repository), Apple's Firmware-11.4.2.1, rainbow-emu
and testlib, found as rainbos-color's core/test_e2e.py finds them. Everything it writes goes under
build/hold-menu-color.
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
from test_e2e import run, screen_rows  # noqa: E402
import emu_model  # noqa: E402

WORK = ROOT / "build/hold-menu-color"
SCREEN = emu_model.SCREEN
# Below the title bar, whose battery icon and clock can change between runs.
BODY = range(22, SCREEN.stop)


def turns(rows):
    """Moves a list by rows, down if positive, five wheel positions a row."""
    return f"turn {5 if rows > 0 else -5}\nwait 300ms\n" * abs(rows)


OPEN = "press select\nwait 1500ms\n"
BACK = "press menu\nwait 1500ms\n"
# Choose English and spend the wheel's first four positions, which move nothing. The main menu has Music
# highlighted.
BOOT = "wait 12s\npress select\nwait 1s\nturn 4\nwait 300ms\n"
# 1.2.1's unwind to a screen in the history, which script 1855 calls and a pressed Menu does not.
UNWIND = "probe-at 0xc4ab0 heap\n"


def held(depth):
    """Hold Menu 1.5 s, past the firmware's threshold of about 1 s, then wait as long as pressing it depth times
    takes."""
    return ("screenshot before.png\n" + UNWIND + "log hold\nhold menu 1500ms\n"
            + f"wait {1600 * depth - 1500}ms\nscreenshot home.png\n")


def pressed(depth):
    """What held stands for in each run's twin: Menu pressed once for each screen above the main menu."""
    return "screenshot before.png\n" + UNWIND + "log hold\n" + BACK * depth + "screenshot home.png\n"


# Music, Artists, All, All: every song. On the way, open the songs and go back from them with a pressed Menu.
MUSIC = (OPEN + turns(1) + OPEN + OPEN + "screenshot albums.png\n" + OPEN + "screenshot songs.png\n" + BACK
         + "screenshot back.png\n" + OPEN)
# Music, Songs, the first song, which opens Now Playing. Songs is Music's fourth row: Compilations is hidden.
NOW_PLAYING = OPEN + turns(3) + OPEN + OPEN + "wait 2s\n"
# Settings, the main menu's fourth row, then its first item, About.
SETTINGS = turns(3) + OPEN + OPEN
TOP = "turn -40\nwait 300ms\n"


def row(n):
    return TOP + (f"turn {5 * n + 4}\nwait 300ms\n" if n else "")


# From the main menu: open Music, Extras and Settings and the first item in each, back with Menu each time. Each list
# remembers its row, and the first turn after Menu can lose up to four positions, so every move turns to the top of its
# list first, then down four positions more than it needs.
TOUR = "".join(row(n) + OPEN + f"screenshot tour-{menu}.png\n" + TOP + OPEN + f"screenshot tour-{menu}-1.png\n"
               + BACK + BACK for n, menu in ((0, "music"), (2, "extras"), (3, "settings")))
TOUR_SHOTS = [f"tour-{m}{s}.png" for m in ("music", "extras", "settings") for s in ("", "-1")]
# In rainbow-emu the firmware stops taking input some 30 s after a song starts, so Now Playing has no tour.
PLACES = {"music": (MUSIC, 4, TOUR), "now-playing": (NOW_PLAYING, 3, ""), "settings": (SETTINGS, 2, TOUR)}
UNHELD = BOOT + MUSIC + held(1) + BACK + "screenshot after.png\n"


class HoldMenuOnTheColor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for p in emu_model.NEEDS:
            if not p.exists():
                raise unittest.SkipTest(f"{p} is missing; see rainbos-color's core/test_e2e.py")
        WORK.mkdir(parents=True, exist_ok=True)
        area = emu_model.build_area(WORK)
        run(sys.executable, *BUILD_EXT, "--stock", STOCK, "--out", WORK, HERE)
        disks = {"ext": ("hold-menu",), "control": ()}
        for disk, names in disks.items():
            run(TESTLIB, "--tracks", 100, *(a for n in names for a in ("--add", f"RainbOS/ext/{n}.rbx={WORK / n}.rbx")),
                "--out", WORK / f"disk-{disk}.img")

        def start(name, script, disk):
            (WORK / f"{name}.txt").write_text(script)
            out = WORK / name
            shutil.rmtree(out, ignore_errors=True)
            (WORK / f"{name}.img").unlink(missing_ok=True)
            out.mkdir()
            firmware = STOCK if name == "stock" else area
            return subprocess.Popen(
                [str(EMU), "--firmware", str(firmware), "--disk", str(WORK / f"disk-{disk}.img"), *emu_model.EMU_ARGS,
                 "--quiet", "--power", "battery", "--script", str(WORK / f"{name}.txt"), "--out", str(out),
                 "--save-disk", str(WORK / f"{name}.img")],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

        cls.logs, cls.loads = {}, {}
        runs = {name: start(name, script, disk) for name, script, disk in cls.RUNS}
        for name, p in runs.items():
            output = p.communicate()[0]
            log = WORK / name / "run.log"
            cls.logs[name] = output + (log.read_text() if log.exists() else "")
            r = subprocess.run([str(TESTLIB), "cat", str(WORK / f"{name}.img"), "RainbOS/load.txt"],
                               capture_output=True, text=True)
            cls.loads[name] = r.stdout if r.returncode == 0 else None

    RUNS = (*((name, BOOT + script + held(depth) + tour, "ext") for name, (script, depth, tour) in PLACES.items()),
            *((f"{name}-pressed", BOOT + script + pressed(depth) + tour, "ext")
              for name, (script, depth, tour) in PLACES.items()),
            ("control", UNHELD, "control"), ("stock", UNHELD, "control"))

    def screen(self, name, shot, rows=BODY):
        return screen_rows((WORK / name / shot).read_bytes(), rows)

    def unwound(self, name):
        """Whether the screen history was unwound after the hold."""
        return "0x000c4ab0" in self.logs[name].split(" s] hold\n", 1)[1]

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_the_extension_logs_that_it_rewrote_the_hold(self):
        self.assertIn("hold-menu: holding Menu goes to the main menu", self.loads["music"])
        self.assertNotIn("hold-menu", self.loads["control"] or "")

    def test_holding_menu_goes_to_the_main_menu_as_pressing_it_back_there_does(self):
        for name in PLACES:
            with self.subTest(name):
                self.assertTrue(self.unwound(name))
                self.assertFalse(self.unwound(f"{name}-pressed"))
                self.assertEqual(self.screen(name, "before.png"), self.screen(f"{name}-pressed", "before.png"))
                self.assertNotEqual(self.screen(name, "before.png"), self.screen(name, "home.png"))
                self.assertEqual(self.screen(name, "home.png"), self.screen(f"{name}-pressed", "home.png"))

    def test_a_pressed_menu_goes_back_one_screen(self):
        self.assertNotEqual(self.screen("music", "songs.png"), self.screen("music", "albums.png"))
        self.assertEqual(self.screen("music", "back.png"), self.screen("music", "albums.png"))

    def test_after_going_home_every_menu_opens_as_after_pressing_menu(self):
        for name, (_, _, tour) in PLACES.items():
            for shot in TOUR_SHOTS if tour else ():
                with self.subTest(name=name, shot=shot):
                    self.assertEqual(self.screen(name, shot), self.screen(f"{name}-pressed", shot))

    def test_without_the_extension_a_held_menu_stays_as_on_stock(self):
        self.assertFalse(self.unwound("control"))
        self.assertEqual(self.screen("control", "home.png"), self.screen("control", "before.png"))
        self.assertEqual(self.screen("control", "after.png"), self.screen("control", "albums.png"))
        for shot in ("before.png", "home.png", "after.png"):
            with self.subTest(shot):
                self.assertEqual(self.screen("control", shot), self.screen("stock", shot))


if __name__ == "__main__":
    unittest.main(verbosity=2)
