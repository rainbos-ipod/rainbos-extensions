#!/usr/bin/env python3
"""End-to-end check of Podcast Descriptions in rainbow-emu.

    python3 extensions/descriptions/test_descriptions.py

Builds the core, Podcast Descriptions and a firmware area with the core, and testlib disks of 20 silent songs of
30 s with --podcasts: two shows, Rainbow Cast with Long Description (HTML), Short Description and No Description,
and Second Show with five long plain descriptions. Disks: with Podcast Descriptions, and with no extension. When
the development player's database copy is there (~/ipod-research/4g-mono/0037/db/iTunesDB, or
$RAINBOW_PODCAST_DB), two more disks hold it as their iTunesDB, with and without the extension. Then it boots them in rainbow-emu at once, on battery:

- browse, browse-none and browse-stock: Music, Podcasts, Rainbow Cast, plays Long Description and shows Now Playing,
  then holds Select on Short Description; with the extension, with none, and on Apple's firmware.
- dev and dev-none: on the development player's database, boots with the extension and without it.

Every run's RainbOS/heap.txt gives the heap used after the import, for what the descriptions took.

Needs what core/test_e2e.py needs, found the same way by core/paths.py. Everything it writes goes under
build/descriptions-test, or $DESCRIPTIONS_WORK.
"""

import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
CORE = HERE.parent.parent / "core"
sys.path.insert(0, str(CORE))
from paths import EMU, HOME, INSTALLER, REPO, STOCK, TESTLIB  # noqa: E402
from test_e2e import AREA_BYTES, run, screen_rows  # noqa: E402

WORK = Path(os.environ.get("DESCRIPTIONS_WORK", REPO / "build/descriptions-test"))
DEV_DB = Path(os.environ.get("RAINBOW_PODCAST_DB", HOME / "ipod-research/4g-mono/0037/db/iTunesDB"))
TRACKS = 20
SECONDS = 30
BODY = range(20, 128)
NOW_PLAYING_TRACK = range(39, 87)
NOW_PLAYING_POSITION = range(23, 33)

# Choose English; the main menu has Music highlighted, and the wheel's first four positions move nothing.
BOOT = "wait 10s\npress select\nwait 1s\nturn 4\nwait 300ms\n"
OPEN = "press select\nwait 2s\n"
BACK = "press menu\nwait 2s\n"
HOLD = "hold select 1500ms\nwait 1s\n"
# The wheel ignores four positions after some screen changes, which this spends, checked by eye.
DEAD = "turn 4\nwait 300ms\n"


def down(rows):
    return f"turn {5 * rows}\nwait 500ms\n" if rows else ""


PODCASTS = 4
SHORT = 1
# From the main menu: Music, Podcasts, and Rainbow Cast's episodes.
TO_EPISODES = OPEN + down(PODCASTS) + OPEN + "screenshot shows.png\n" + OPEN + "screenshot episodes.png\n"
BROWSE = (BOOT + TO_EPISODES + OPEN + "wait 3s\nscreenshot np.png\n" + BACK + DEAD + down(SHORT)
          + "screenshot before.png\n" + HOLD + "screenshot held.png\n")
IDLE = BOOT + "wait 5s\n"

class DescriptionsInEmulator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for p in (STOCK, EMU, INSTALLER, TESTLIB):
            if not p.exists():
                raise unittest.SkipTest(f"{p} is missing; see core/test_e2e.py")
        shutil.rmtree(WORK, ignore_errors=True)
        WORK.mkdir(parents=True)
        run(sys.executable, CORE / "build.py", "--stock", STOCK, "--out", WORK / "core")
        run(sys.executable, CORE / "build_ext.py", "--stock", STOCK, "--out", WORK, HERE)
        stock_area = WORK / "stock-area.bin"
        stock_area.write_bytes(STOCK.read_bytes().ljust(AREA_BYTES, b"\0"))
        base = WORK / "base.bin"
        run(INSTALLER, "backup", "--file", stock_area, "--out", base)
        area = WORK / "area.bin"
        run(INSTALLER, "build", "--stock", STOCK, "--base", base, "--patch", WORK / "core/rainbos-core.json",
            "--out", area)
        # The core writes its report only where RainbOS exists, so a disk with no extension gets a file there.
        keep = WORK / "keep.txt"
        keep.write_text("keep\n")
        cls.dev = DEV_DB.exists()
        disks = {"ext": ("descriptions",), "none": ()}
        if cls.dev:
            disks |= {"dev-ext": ("descriptions",), "dev-none": ()}
        for disk, names in disks.items():
            run(TESTLIB, "--tracks", TRACKS, "--audio", "--seconds", SECONDS, "--podcasts",
                "--add", f"RainbOS/keep.txt={keep}",
                *(a for n in names for a in ("--add", f"RainbOS/ext/{n}.rbx={WORK / n}.rbx")),
                *(("--itunesdb", DEV_DB) if disk.startswith("dev") else ()), "--out", WORK / f"disk-{disk}.img")

        def start(name, script, disk, firmware):
            (WORK / f"{name}.txt").write_text(script)
            out = WORK / name
            out.mkdir()
            return subprocess.Popen(
                [str(EMU), "--firmware", str(firmware), "--disk", str(WORK / f"disk-{disk}.img"), "--board",
                 "0x50013", "--quiet", "--power", "battery", "--script", str(WORK / f"{name}.txt"), "--out", str(out),
                 "--save-disk", str(out / "disk.img")],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

        runs = {"browse": (BROWSE, "ext", area), "browse-none": (BROWSE, "none", area),
                "browse-stock": (BROWSE, "none", STOCK)}
        if cls.dev:
            runs |= {"dev": (IDLE, "dev-ext", area), "dev-none": (IDLE, "dev-none", area)}
        procs = {name: start(name, *args) for name, args in runs.items()}
        cls.logs = {}
        for name, p in procs.items():
            output = p.communicate()[0]
            log = WORK / name / "run.log"
            cls.logs[name] = output + (log.read_text() if log.exists() else "")

    def shot(self, name, shot):
        return (WORK / name / shot).read_bytes()

    def screen(self, name, shot, rows=BODY):
        return screen_rows(self.shot(name, shot), rows)

    def report(self, name, path="RainbOS/heap.txt"):
        r = subprocess.run([str(TESTLIB), "cat", str(WORK / name / "disk.img"), path], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def used_after_import(self, name):
        """The heap used after the import, and what the extension held then, from the core's report."""
        line = next(l for l in self.report(name).splitlines() if l.startswith("event=import "))
        held = re.search(r"ext\.descriptions=(\d+)/", line)
        return int(re.search(r" used=(\d+)", line).group(1)), int(held.group(1)) if held else 0

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_the_extension_loads(self):
        load = self.report("browse", "RainbOS/load.txt")
        self.assertRegex(load, r"(?m)^hook import_tracks at 0xb6748$")
        self.assertRegex(load, r"(?m)^hook import_kind at 0xb6c14$")

    def test_the_descriptions_heap_is_given_back(self):
        # testlib's seven descriptions are 20,418 UTF-16 units, 40,836 bytes in the database.
        with_ext, kept = self.used_after_import("browse")
        without, _ = self.used_after_import("browse-none")
        self.assertGreater(without - with_ext, 30_000)
        # What the extension keeps: 12 bytes a description, in a table that doubles.
        self.assertLessEqual(kept, 12 * 32)

    def test_the_development_players_descriptions_heap_is_given_back(self):
        if not self.dev:
            self.skipTest(f"{DEV_DB} is missing")
        with_ext, kept = self.used_after_import("dev")
        without, _ = self.used_after_import("dev-none")
        # Its 40 descriptions are 87,854 bytes in the database.
        self.assertGreater(without - with_ext, 70_000)
        self.assertLessEqual(kept, 12 * 64)

    def test_podcasts_episodes_and_playback_are_stock(self):
        for shot in ("shows.png", "episodes.png"):
            with self.subTest(shot):
                self.assertEqual(self.screen("browse", shot), self.screen("browse-stock", shot))
                self.assertEqual(self.screen("browse-none", shot), self.screen("browse-stock", shot))
        for rows in (NOW_PLAYING_TRACK, NOW_PLAYING_POSITION):
            self.assertEqual(self.screen("browse", "np.png", rows), self.screen("browse-stock", "np.png", rows))

    def test_a_hold_on_an_episode_is_apples(self):
        for name in ("browse", "browse-none", "browse-stock"):
            with self.subTest(name):
                self.assertEqual(self.screen(name, "held.png"), self.screen(name, "before.png"))

if __name__ == "__main__":
    unittest.main(verbosity=2)
