#!/usr/bin/env python3
"""End-to-end check of Podcast Descriptions in rainbow-emu.

    python3 extensions/descriptions/test_descriptions.py

Builds the core, Podcast Descriptions, Up Next and a firmware area with the core, and testlib disks of 20 silent
songs of 30 s with --podcasts: two shows, Rainbow Cast with Long Description (HTML), Short Description and No
Description, and Second Show with five long plain descriptions. Disks: with Podcast Descriptions, with it and Up
Next, and with no extension. When the development player's database copy is there
(~/ipod-research/4g-mono/0037/db/iTunesDB, or $RAINBOW_PODCAST_DB), two more disks hold it as their iTunesDB, with
and without the extension. Then it boots them in rainbow-emu at once, on battery:

- browse, browse-none and browse-stock: Music, Podcasts, Rainbow Cast, plays Long Description and shows Now Playing,
  then holds Select on Short Description; with the extension, with none, and on Apple's firmware.
- desc: holds Select on Long Description and chooses Description, pages to its end, goes back to Options with Menu,
  opens it and goes back again, and goes back to the episodes; then the same on Short Description; then holds Select
  on No Description. Free heap is probed in Options before the list opens and each time it closes.
- both: plays a song from Songs, then holds Select on Long Description in Rainbow Cast, with Up Next loaded too.
- dev and dev-none: on the development player's database, NPR Music's first episode, with the extension: Options
  and its Description; and boots without it.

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
PAGE = "turn 30\nwait 1s\n"


def down(rows):
    return f"turn {5 * rows}\nwait 500ms\n" if rows else ""


SONGS, PODCASTS = 3, 4
LONG, SHORT, NONE = 0, 1, 2
# From the main menu: Music, Podcasts, and Rainbow Cast's episodes.
TO_EPISODES = OPEN + down(PODCASTS) + OPEN + "screenshot shows.png\n" + OPEN + "screenshot episodes.png\n"
HEAP = "probe heap\n"
BROWSE = (BOOT + TO_EPISODES + OPEN + "wait 3s\nscreenshot np.png\n" + BACK + DEAD + down(SHORT)
          + "screenshot before.png\n" + HOLD + "screenshot held.png\n")
# The long description has 31 rows; its last page shows after five pages and the wheel's end.
DESC = (BOOT + TO_EPISODES + HOLD + "screenshot options.png\nlog options\n" + HEAP + OPEN
        + "screenshot long1.png\n" + PAGE + "screenshot long2.png\n" + PAGE + "screenshot long3.png\n"
        + "turn 1000\nwait 1s\nscreenshot long-end.png\n" + BACK + "screenshot back.png\nlog closed\n" + HEAP
        + OPEN + "turn 1000\nwait 1s\n" + BACK + "log closed-again\n" + HEAP + BACK
        + "screenshot episodes-back.png\n" + DEAD + down(SHORT) + HOLD + "log short-options\n" + HEAP + OPEN
        + "screenshot short.png\n" + BACK
        + "log closed-short\n" + HEAP + OPEN + BACK + "log closed-short-again\n" + HEAP + BACK + DEAD + down(NONE - SHORT) + "screenshot none-before.png\n" + HOLD + "screenshot none-held.png\n"
)
BOTH = (BOOT + OPEN + down(SONGS) + OPEN + OPEN + "wait 3s\n" + BACK + BACK + "turn -100\nwait 1s\n" + DEAD
        + down(PODCASTS) + OPEN + OPEN + HOLD + "screenshot options.png\n" + "turn 15\nwait 500ms\n" + OPEN
        + "screenshot description.png\n")
# NPR Music is Podcasts' fourth row on the development player's database.
NPR = 3
DEV = (BOOT + OPEN + down(PODCASTS) + OPEN + DEAD + down(NPR) + OPEN + "screenshot episodes.png\n" + HOLD
       + "screenshot options.png\n" + OPEN + "screenshot description.png\n" + "turn 2000\nwait 2s\n"
       + "screenshot description-end.png\n")
IDLE = BOOT + "wait 5s\n"

# SHA-256 of screens below the title bar, from runs whose screenshots were checked by eye: Options on an episode
# with nothing playing, Description alone; the long description's first page, "Welcome to / Rainbow Cast, /
# episode one: Tom / & Jerry <live>." and its first paragraph; two pages on; its last page, with the address too
# wide for a row cut into rows and "end." last; the short one, "A short / description."; Options with Up Next and
# a song playing: Play Next, Play Last, Add to On-The-Go and Description; and on the development player's database,
# Options and the first and last pages of NPR Music's first episode's description.
OPTIONS_SCREEN = "59e55cfeb0a4ea8de0d5e70808512abbecc74881921fa1abf76be2e6c57e5949"
LONG_FIRST_SCREEN = "43f9ad0c7292b5de72fe3dde09337b03f4af13e02e07f015fa0fb45e240cc9ad"
LONG_THIRD_SCREEN = "4764beb3418f4b79827339a4934eb5e8651d0443d5b3393162c78cebfa33f22a"
LONG_END_SCREEN = "0eae684eb089890f113d07cec8b019260af20d6cc1192858663fc178d97e6e90"
SHORT_SCREEN = "4dffbb2a51b58d59a34d0bf3ea4e360ee0d4a9ab7ee3c22a743d6bdc947bbfaa"
BOTH_OPTIONS_SCREEN = "ee18d5d8a08dc07bdab3d652b37c62e03b1d40d943c10106be9615386b199bf9"
DEV_FIRST_SCREEN = "be9900e640648256a4f1f2614df4bf86cb42b2346b47d9fa9690aa062ae91a2e"
DEV_END_SCREEN = "0e87319fad5eeffa2cc7930e80bbb0d58990f6f072260e6210b6a55a939d2fad"


class DescriptionsInEmulator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for p in (STOCK, EMU, INSTALLER, TESTLIB):
            if not p.exists():
                raise unittest.SkipTest(f"{p} is missing; see core/test_e2e.py")
        shutil.rmtree(WORK, ignore_errors=True)
        WORK.mkdir(parents=True)
        run(sys.executable, CORE / "build.py", "--stock", STOCK, "--out", WORK / "core")
        for ext in (HERE, HERE.parent / "up-next"):
            run(sys.executable, CORE / "build_ext.py", "--stock", STOCK, "--out", WORK, ext)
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
        disks = {"ext": ("descriptions",), "both": ("descriptions", "up-next"), "none": ()}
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
                "browse-stock": (BROWSE, "none", STOCK), "desc": (DESC, "ext", area), "both": (BOTH, "both", area)}
        if cls.dev:
            runs |= {"dev": (DEV, "dev-ext", area), "dev-none": (IDLE, "dev-none", area)}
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

    def heap(self, name, after):
        """Free heap from the probe after a log line."""
        return int(self.logs[name].split(f" s] {after}\n", 1)[1].split("probe heap", 1)[1].split("(")[1].split(")")[0])

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_the_extension_loads(self):
        load = self.report("desc", "RainbOS/load.txt")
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

    def test_without_the_extension_a_hold_on_an_episode_is_apples(self):
        for name in ("browse-none", "browse-stock"):
            with self.subTest(name):
                self.assertEqual(self.screen(name, "held.png"), self.screen(name, "before.png"))

    def test_an_episode_with_a_description_opens_options_with_description(self):
        self.assertEqual(self.screen("desc", "options.png"), OPTIONS_SCREEN)
        self.assertEqual(self.screen("browse", "held.png"), OPTIONS_SCREEN)

    def test_the_description_shows_wrapped_with_tags_gone(self):
        self.assertEqual(self.screen("desc", "long1.png"), LONG_FIRST_SCREEN)
        self.assertEqual(self.screen("desc", "long3.png"), LONG_THIRD_SCREEN)
        self.assertEqual(self.screen("desc", "long-end.png"), LONG_END_SCREEN)
        self.assertEqual(self.screen("desc", "short.png"), SHORT_SCREEN)

    def test_a_long_description_scrolls(self):
        pages = [self.screen("desc", f"{p}.png") for p in ("long1", "long2", "long3", "long-end")]
        self.assertEqual(len(set(pages)), len(pages))

    def test_menu_goes_back_to_options_then_the_episodes(self):
        self.assertEqual(self.screen("desc", "back.png"), OPTIONS_SCREEN)
        self.assertEqual(self.screen("desc", "episodes-back.png"), self.screen("desc", "episodes.png"))

    def test_an_episode_without_a_description_has_no_description_row(self):
        self.assertEqual(self.screen("desc", "none-held.png"), self.screen("desc", "none-before.png"))

    def test_the_heap_after_the_list_closes_is_the_heap_before(self):
        # The first open and close from an Options leaves a little of the heap taken, 152 bytes on the long
        # description and 20 on the short one, none of it the extension's (its allocations are counted apart, below)
        # and not again: each open and close after it leaves the heap as it was.
        self.assertLessEqual(self.heap("desc", "options") - self.heap("desc", "closed"), 256)
        self.assertEqual(self.heap("desc", "closed-again"), self.heap("desc", "closed"))
        self.assertLessEqual(self.heap("desc", "short-options") - self.heap("desc", "closed-short"), 256)
        self.assertEqual(self.heap("desc", "closed-short-again"), self.heap("desc", "closed-short"))
        # The core's report counts what the extension holds through alloc: its table at the import, and more, the
        # text and its rows, while a list was open.
        held = [tuple(map(int, m)) for m in re.findall(r"ext\.descriptions=(\d+)/(\d+)", self.report("desc"))]
        self.assertGreater(max(most for _, most in held), held[1][0])

    def test_with_up_next_options_has_both(self):
        self.assertEqual(self.screen("both", "options.png"), BOTH_OPTIONS_SCREEN)
        self.assertEqual(self.screen("both", "description.png"), LONG_FIRST_SCREEN)

    def test_the_development_players_database(self):
        if not self.dev:
            self.skipTest(f"{DEV_DB} is missing")
        self.assertEqual(self.screen("dev", "options.png"), OPTIONS_SCREEN)
        self.assertEqual(self.screen("dev", "description.png"), DEV_FIRST_SCREEN)
        self.assertEqual(self.screen("dev", "description-end.png"), DEV_END_SCREEN)


if __name__ == "__main__":
    unittest.main(verbosity=2)
