#!/usr/bin/env python3
"""End-to-end check of the Hold Menu extension on the iPod 3G, in rainbow-emu --model 3g.

    python3 hold-menu/test_hold_menu_3g.py

The 3G's suite: test_hold_menu.py is the 4G mono's. It builds rainbos-3g's core and Hold Menu for the 3G, the area
with rainbos-3g's core/area.py, and boots it eight times at once on 100-track testlib disks:

- music, now-playing, settings: a disk with Hold Menu. Each opens a place three, three and two screens deep (every
  song under Music, Albums, All; Now Playing from Music, Songs; Settings, About) and holds Menu there. music and
  settings then open the highlighted main menu item and its first item, and go back.
- the same three names with -pressed: the same inputs, with Menu pressed back to the main menu instead of held. The
  held runs must land on the same screens and go on the same, and only they unwind the screen history through
  2.3's unwind, 0xbac80.
- control: no extension, Menu held deep in Music, then pressed. stock: the same on Apple's firmware.

Needs rainbos-3g (RAINBOS_3G_FIRMWARE, else beside this repository), Apple's Firmware-2.2.3, rainbow-emu and
testlib, found as rainbos-3g's core/test_e2e.py finds them. Everything it writes goes under build/hold-menu-3g.
"""

import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

os.environ["RAINBOS_MODEL"] = "ipod-3g"
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from firmware import BUILD_EXT, CORE, ROOT  # noqa: E402
from paths import EMU, STOCK, TESTLIB  # noqa: E402
from test_e2e import build_area, run, screen_rows  # noqa: E402

WORK = ROOT / "build/hold-menu-3g"
SCREEN = range(128)

OPEN = "press select\nwait 1500ms\n"
BACK = "press menu\nwait 1500ms\n"
# Choose English. The main menu has Music highlighted. On the 3G six wheel positions move a fresh list one row.
BOOT = "wait 4s\npress select\nwait 1s\n"
# 2.3's unwind to a screen in the history, which 0x6a4 calls and a pressed Menu does not, and a word to log there:
# the heap's free bytes.
UNWIND = "probe-define free 0x28380504 w32\nprobe-at 0xbac80 free\n"


def turns(rows):
    return f"turn {6 * rows}\nwait 500ms\n"


def held(depth):
    """Hold Menu 1.5 s, past the firmware's threshold of about 1 s, then wait as long as pressing it depth times
    takes."""
    return ("screenshot before.png\n" + UNWIND + "log hold\nhold menu 1500ms\n"
            + f"wait {1600 * depth - 1500}ms\nscreenshot home.png\n")


def pressed(depth):
    """What held stands for in each run's twin: Menu pressed once for each screen above the main menu."""
    return "screenshot before.png\n" + UNWIND + "log hold\n" + BACK * depth + "screenshot home.png\n"


# Music, Albums, All: every song. On the way, open the songs, go back from them with a pressed Menu and open them
# again.
MUSIC = OPEN + turns(2) + OPEN + "screenshot albums.png\n" + OPEN + "screenshot songs.png\n" + BACK \
    + "screenshot back.png\n" + OPEN
# Music, Songs, the first song, which opens Now Playing.
NOW_PLAYING = OPEN + turns(3) + OPEN + OPEN + "wait 2s\n"
# Settings, its first item, About.
SETTINGS = turns(2) + OPEN + OPEN
# After going home: open the highlighted item and its first item, then go back from both.
AFTER = OPEN + "screenshot after-1.png\n" + OPEN + "screenshot after-2.png\n" + BACK + BACK \
    + "screenshot after-3.png\n"
AFTER_SHOTS = ("after-1.png", "after-2.png", "after-3.png")
PLACES = {"music": (MUSIC, 3, AFTER), "now-playing": (NOW_PLAYING, 3, ""), "settings": (SETTINGS, 2, AFTER)}
# Without Hold Menu: hold Menu deep in Music, then press it.
UNHELD = BOOT + MUSIC + held(1) + BACK + "screenshot after.png\n"


class HoldMenuOnThe3G(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for p in (STOCK, EMU, TESTLIB):
            if not p.exists():
                raise unittest.SkipTest(f"{p} is missing; see rainbos-3g's core/test_e2e.py")
        WORK.mkdir(parents=True, exist_ok=True)
        run(sys.executable, CORE / "build.py", "--stock", STOCK, "--out", WORK / "core")
        run(sys.executable, *BUILD_EXT, "--stock", STOCK, "--out", WORK, HERE)
        area = build_area(WORK / "core/rainbos-core.json", WORK / "area.bin")

        run(TESTLIB, "--tracks", 100, "--add", f"RainbOS/ext/hold-menu.rbx={WORK / 'hold-menu.rbx'}",
            "--out", WORK / "disk-ext.img")
        run(TESTLIB, "--tracks", 100, "--out", WORK / "disk-control.img")

        def start(name, script, disk):
            (WORK / f"{name}.txt").write_text(script)
            out = WORK / name
            shutil.rmtree(out, ignore_errors=True)
            (WORK / f"{name}.img").unlink(missing_ok=True)
            out.mkdir()
            firmware = STOCK if name == "stock" else area
            return subprocess.Popen(
                [str(EMU), "--model", "3g", "--firmware", str(firmware), "--disk", str(WORK / f"disk-{disk}.img"),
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

    RUNS = (*((name, BOOT + script + held(depth) + after, "ext") for name, (script, depth, after) in PLACES.items()),
            *((f"{name}-pressed", BOOT + script + pressed(depth) + after, "ext")
              for name, (script, depth, after) in PLACES.items()),
            ("control", UNHELD, "control"), ("stock", UNHELD, "control"))

    def screen(self, name, shot, rows=SCREEN):
        return screen_rows((WORK / name / shot).read_bytes(), rows)

    def unwound(self, name):
        """Whether the screen history was unwound after the hold."""
        return "CPU at 0x000bac80: probe free" in self.logs[name].split(" s] hold\n", 1)[1]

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
                self.assertNotEqual(self.screen(name, "before.png"), self.screen(name, "home.png"))
                self.assertEqual(self.screen(name, "before.png"), self.screen(f"{name}-pressed", "before.png"))
                self.assertEqual(self.screen(name, "home.png"), self.screen(f"{name}-pressed", "home.png"))

    def test_a_pressed_menu_goes_back_one_screen(self):
        self.assertNotEqual(self.screen("music", "songs.png"), self.screen("music", "albums.png"))
        self.assertEqual(self.screen("music", "back.png"), self.screen("music", "albums.png"))

    def test_after_going_home_the_menus_open_as_after_pressing_menu(self):
        for name, (_, _, after) in PLACES.items():
            for shot in AFTER_SHOTS if after else ():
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
