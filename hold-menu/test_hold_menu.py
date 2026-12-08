#!/usr/bin/env python3
"""End-to-end check of the Hold Menu extension in rainbow-emu.

    python3 hold-menu/test_hold_menu.py

Builds the core, Hold Menu, Album Artists and a firmware area with the core, then boots the area in rainbow-emu ten
times at once on 100-track testlib disks:

- music, now-playing, settings, album-artists: a disk with both extensions. Each opens a place four, three, two and
  three screens deep (every song under Music, Artists; Now Playing; Settings, Main Menu; an album artist's albums)
  and holds Menu there. All but now-playing then tour the main menu: Music, Extras and Settings and the first item
  of each, then Shuffle Songs.
- the same four names with -pressed: the same inputs, with Menu pressed back to the main menu instead of held. The
  held runs must land on the same screens and tour them the same, as the findings of ticket 0068 expect, since the
  unwind pops screens with the pop a pressed Menu uses. Only the held runs unwind the history through 0xaad88.
- control: Album Artists alone, Menu held deep in Music, then pressed. stock: the same on Apple's firmware.

Needs what core/test_e2e.py needs, found the same way by core/paths.py. Everything it writes goes under
build/hold-menu.
"""

import shutil
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from firmware import CORE, ROOT  # noqa: E402
from paths import EMU, INSTALLER, STOCK, TESTLIB  # noqa: E402
from test_e2e import AREA_BYTES, run, screen_rows  # noqa: E402

WORK = ROOT / "build/hold-menu"
SCREEN = range(128)


def turns(rows):
    """Moves a list by rows, down if positive, five wheel positions a row."""
    return f"turn {5 if rows > 0 else -5}\nwait 300ms\n" * abs(rows)


OPEN = "press select\nwait 1500ms\n"
BACK = "press menu\nwait 1500ms\n"
# Choose English and spend the wheel's first four positions, which move nothing. The main menu has Music
# highlighted.
BOOT = "wait 12s\npress select\nwait 1s\nturn 4\nwait 300ms\n"
# The unwind to a screen in the history, 0xaad88, which script 1855 calls and a pressed Menu does not.
UNWIND = "probe-at 0xaad88 heap\n"


def held(depth):
    """Hold Menu 1.5 s, past the firmware's threshold of about 1 s, then wait as long as pressing it depth times
    takes, so that the clock in Extras reads the same in both runs."""
    return ("screenshot before.png\n" + UNWIND + "log hold\nhold menu 1500ms\n"
            + f"wait {1600 * depth - 1500}ms\nscreenshot home.png\n")


def pressed(depth):
    """What held stands for in each run's twin: Menu pressed once for each screen above the main menu."""
    return "screenshot before.png\n" + UNWIND + "log hold\n" + BACK * depth + "screenshot home.png\n"


# Each place to hold Menu, as a script that opens it from the main menu, and how many screens deep it is.
# Music, Artists, All, All: every song. On the way, open the songs and go back from them with a pressed Menu.
MUSIC = (OPEN + turns(1) + OPEN + OPEN + "screenshot albums.png\n" + OPEN + "screenshot songs.png\n" + BACK
         + "screenshot back.png\n" + OPEN)
# Music, Songs, the first song, which opens Now Playing. Songs is Music's fifth row with Album Artists.
NOW_PLAYING = OPEN + turns(4) + OPEN + OPEN + "wait 2s\n"
# Settings, Main Menu.
SETTINGS = turns(2) + OPEN + turns(1) + OPEN
# Music, Album Artists, Yarfapa Dunpa, as in extensions/album-artists: that album artist's albums.
ALBUM_ARTISTS = OPEN + turns(2) + OPEN + turns(5) + OPEN
# From the main menu: open Music, Extras and Settings and the first item in each, back with Menu each time, then open
# Shuffle Songs, which opens Now Playing. Each list remembers its row, and the first turn after Menu can lose up to
# four positions, so every move turns to the top of its list first, then down four positions more than it needs.
TOP = "turn -40\nwait 300ms\n"


def row(n):
    return TOP + (f"turn {5 * n + 4}\nwait 300ms\n" if n else "")


TOUR = "".join(row(n) + OPEN + f"screenshot tour-{menu}.png\n" + TOP + OPEN + f"screenshot tour-{menu}-1.png\n"
               + BACK + BACK for n, menu in enumerate(("music", "extras", "settings"))) \
    + row(3) + OPEN + "wait 2s\nscreenshot tour-shuffle.png\n"
# Each tour screen with the rows compared. Shuffle Songs picks its song at random, so only Now Playing's title bar is
# compared.
TOUR_SHOTS = {"tour-music.png": SCREEN, "tour-music-1.png": SCREEN, "tour-extras.png": SCREEN,
              "tour-extras-1.png": SCREEN, "tour-settings.png": SCREEN, "tour-settings-1.png": SCREEN,
              "tour-shuffle.png": range(20)}
# Each place to hold Menu: how it opens from the main menu, how many screens deep it is, and what follows going home.
# In rainbow-emu the firmware stops taking input some 30 s after a song starts, held or pressed, so Now Playing has no
# tour.
PLACES = {"music": (MUSIC, 4, TOUR), "now-playing": (NOW_PLAYING, 3, ""), "settings": (SETTINGS, 2, TOUR),
          "album-artists": (ALBUM_ARTISTS, 3, TOUR)}
# Without Hold Menu: hold Menu deep in Music, then press it.
UNHELD = BOOT + MUSIC + held(1) + BACK + "screenshot after.png\n"


class HoldMenuInEmulator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for p in (STOCK, EMU, INSTALLER, TESTLIB):
            if not p.exists():
                raise unittest.SkipTest(f"{p} is missing; see core/test_e2e.py")
        WORK.mkdir(parents=True, exist_ok=True)
        run(sys.executable, CORE / "build.py", "--stock", STOCK, "--out", WORK / "core")
        for ext in (HERE, HERE.parent / "album-artists"):
            run(sys.executable, CORE / "build_ext.py", "--stock", STOCK, "--out", WORK, ext)

        stock_area = WORK / "stock-area.bin"
        stock_area.write_bytes(STOCK.read_bytes().ljust(AREA_BYTES, b"\0"))
        base = WORK / "base.bin"
        for p in (base, base.with_name(base.name + ".json")):
            p.unlink(missing_ok=True)
        run(INSTALLER, "backup", "--file", stock_area, "--out", base)
        area = WORK / "area.bin"
        run(INSTALLER, "build", "--stock", STOCK, "--base", base, "--patch", WORK / "core/rainbos-core.json",
            "--out", area)

        disks = {"ext": ("hold-menu", "album-artists"), "control": ("album-artists",)}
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
                [str(EMU), "--firmware", str(firmware), "--disk", str(WORK / f"disk-{disk}.img"), "--board", "0x50013",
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

    # Each place is run twice on the disk with Hold Menu: held, and pressed back to the main menu; both then tour
    # it. The control disk has Album Artists and no Hold Menu; "stock" boots Apple's firmware on it.
    RUNS = (*((name, BOOT + script + held(depth) + tour, "ext") for name, (script, depth, tour) in PLACES.items()),
            *((f"{name}-pressed", BOOT + script + pressed(depth) + tour, "ext")
              for name, (script, depth, tour) in PLACES.items()),
            ("control", UNHELD, "control"), ("stock", UNHELD, "control"))

    def screen(self, name, shot, rows=SCREEN):
        return screen_rows((WORK / name / shot).read_bytes(), rows)

    def unwound(self, name):
        """Whether the screen history was unwound after the hold."""
        return "0x000aad88" in self.logs[name].split(" s] hold\n", 1)[1]

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_the_extension_logs_that_it_rewrote_the_hold(self):
        self.assertIn("hold-menu: holding Menu goes to the main menu", self.loads["music"])
        self.assertNotIn("hold-menu", self.loads["control"])

    def test_holding_menu_goes_to_the_main_menu_as_pressing_it_back_there_does(self):
        for name in PLACES:
            with self.subTest(name):
                self.assertTrue(self.unwound(name))
                self.assertFalse(self.unwound(f"{name}-pressed"))
                self.assertEqual(self.screen(name, "before.png"), self.screen(f"{name}-pressed", "before.png"))
                self.assertEqual(self.screen(name, "home.png"), self.screen(f"{name}-pressed", "home.png"))

    def test_a_pressed_menu_goes_back_one_screen(self):
        self.assertNotEqual(self.screen("music", "songs.png"), self.screen("music", "albums.png"))
        self.assertEqual(self.screen("music", "back.png"), self.screen("music", "albums.png"))

    def test_after_going_home_every_menu_opens_as_after_pressing_menu(self):
        for name, (_, _, tour) in PLACES.items():
            for shot, rows in TOUR_SHOTS.items() if tour else ():
                with self.subTest(name=name, shot=shot):
                    self.assertEqual(self.screen(name, shot, rows), self.screen(f"{name}-pressed", shot, rows))

    def test_without_the_extension_a_held_menu_stays_as_on_stock(self):
        self.assertFalse(self.unwound("control"))
        self.assertEqual(self.screen("control", "home.png"), self.screen("control", "before.png"))
        self.assertEqual(self.screen("control", "after.png"), self.screen("control", "albums.png"))
        for shot in ("before.png", "home.png", "after.png"):
            with self.subTest(shot):
                self.assertEqual(self.screen("control", shot), self.screen("stock", shot))


if __name__ == "__main__":
    unittest.main(verbosity=2)
