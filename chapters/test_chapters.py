#!/usr/bin/env python3
"""End-to-end check of Chapters in rainbow-emu.

    python3 extensions/chapters/test_chapters.py

Builds the core, Chapters and Up Next, a firmware area with the core, and a testlib disk of 10 silent songs of 600 s
rewritten by chapter_disk.py with a podcast playlist: Rainbow Cast's episodes "Chapter track" (an AAC book with a
chapter track of six named chapters), "Database chapters" (an MP3 with a kind 17 list of five) and "Many chapters"
(an AAC book with 200), and Second Show's "No chapters". Then it boots it in rainbow-emu, on battery:

- track: holds Select on "Chapter track" with nothing playing, opens Chapters, scrolls it, and chooses the third
  chapter, which opens Now Playing; goes back, holds again while the episode plays and chooses the fifth; presses
  Next.
- database: plays "Database chapters" from its row, goes back, holds Select on it, opens Chapters and chooses the
  fourth chapter; presses Next, then Previous twice.
- many: holds Select on "Many chapters", opens Chapters, goes to its last row and chooses it.
- none: holds Select on "No chapters" with an episode playing, which opens Options with Up Next's rows only.
- removed: the same disk without Chapters: a hold on "Database chapters" with nothing playing adds to On-The-Go.

A probe after Apple's seek logs each position it moves to, so the test checks each chapter's start to the ms.

Needs what core/test_e2e.py needs, found the same way by core/paths.py. Everything it writes goes under
build/chapters-test, or $CHAPTERS_WORK.
"""

import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
CORE = HERE.parent.parent / "core"
sys.path.insert(0, str(CORE))
sys.path.insert(0, str(HERE))
from paths import EMU, INSTALLER, REPO, STOCK, TESTLIB  # noqa: E402
from test_e2e import AREA_BYTES, run, screen_rows  # noqa: E402
from test_audiobooks import now_playing_times  # noqa: E402
import chapter_disk  # noqa: E402

WORK = Path(os.environ.get("CHAPTERS_WORK", REPO / "build/chapters-test"))
SCREEN_ROWS = 6

BOOT = "wait 10s\npress select\nwait 1s\nturn 4\nwait 300ms\n"
OPEN = "press select\nwait 2s\n"
BACK = "press menu\nwait 2s\n"
HOLD = "hold select 1500ms\nwait 1s\n"
SETTLE = "wait 6s\n"
DEAD = "turn 4\nwait 300ms\n"


def down(rows):
    return f"turn {5 * rows}\nwait 500ms\n" if rows else ""


# Music's Podcasts row, from the main menu with Music highlighted; Rainbow Cast and Second Show.
PODCASTS = 4
TO_SHOWS = OPEN + down(PODCASTS) + OPEN
RAINBOW_CAST = TO_SHOWS + OPEN
SECOND_SHOW = TO_SHOWS + down(1) + OPEN
TRACK, DATABASE, MANY = 0, 1, 2
# Options' rows: with nothing playing, Chapters alone; with something playing, Up Next's three, then Chapters.
UP_NEXT_ROWS = 3

# The audio object, which Apple makes at boot before the core loads extensions, so at one address on every disk
# here; its + 0x2778 is the playing position in ms, which the seek 0xa9c14 stores at 0xa9cbc, so the probe after it
# logs each seek's target. Next and Previous to a chapter seek through the same call.
AUDIO = 0x11F377D4
SEEKS = f"probe-define position {AUDIO + 0x2778:#x} w32\nprobe-at 0xa9cc0 position\n"

# Choosing a chapter opens Now Playing; Menu there goes back to the episodes.
TRACK_RUN = (SEEKS + BOOT + RAINBOW_CAST + HOLD + "screenshot options.png\n" + OPEN + "screenshot chapters.png\n"
             + down(5) + "screenshot chapters-end.png\n" + "turn -100\nwait 1s\n" + down(2) + "log choose 2\n"
             + OPEN + "wait 1s\nscreenshot np-chosen.png\n" + SETTLE + BACK + "screenshot back.png\n" + DEAD + HOLD
             + down(UP_NEXT_ROWS) + "screenshot options-playing.png\n" + OPEN + DEAD + down(4) + "log choose 4\n"
             + OPEN + "wait 1s\nscreenshot np-chosen2.png\nlog next\npress next\nwait 2s\nlog end\n")
DATABASE_RUN = (SEEKS + BOOT + RAINBOW_CAST + down(DATABASE) + OPEN + "wait 3s\n" + BACK + DEAD + HOLD
                + down(UP_NEXT_ROWS) + OPEN + "screenshot chapters.png\n" + DEAD + down(3) + "log choose 3\n" + OPEN
                + "wait 1s\nscreenshot np.png\n"
                + "log next\npress next\nwait 2s\nscreenshot next.png\nlog previous\npress previous\nwait 300ms\n"
                + "press previous\nwait 2s\nscreenshot previous.png\nlog end\n")
MANY_RUN = (SEEKS + BOOT + RAINBOW_CAST + down(MANY) + HOLD + OPEN + "screenshot chapters.png\n"
            + "turn 1100\nwait 3s\nscreenshot chapters-end.png\nlog choose last\n" + OPEN
            + "wait 1s\nscreenshot np.png\nlog end\n")
NONE_RUN = (BOOT + RAINBOW_CAST + down(DATABASE) + OPEN + "wait 3s\n" + BACK + BACK + DEAD + down(1) + OPEN
            + HOLD + "screenshot options.png\n")
REMOVED_RUN = BOOT + RAINBOW_CAST + down(DATABASE) + "screenshot before.png\n" + HOLD + "screenshot held.png\n"


def build(work=WORK):
    """Builds the core, the extensions, the firmware area and the disks under work; returns the area."""
    work.mkdir(parents=True, exist_ok=True)
    run(sys.executable, CORE / "build.py", "--stock", STOCK, "--out", work / "core")
    for ext in (HERE, HERE.parent / "up-next"):
        run(sys.executable, CORE / "build_ext.py", "--stock", STOCK, "--out", work, ext)
    stock_area = work / "stock-area.bin"
    stock_area.write_bytes(STOCK.read_bytes().ljust(AREA_BYTES, b"\0"))
    base = work / "base.bin"
    for p in (base, base.with_name(base.name + ".json")):
        p.unlink(missing_ok=True)
    run(INSTALLER, "backup", "--file", stock_area, "--out", base)
    area = work / "area.bin"
    run(INSTALLER, "build", "--stock", STOCK, "--base", base, "--patch", work / "core/rainbos-core.json", "--out", area)
    book = work / "book.m4b"
    run(TESTLIB, "m4b", "--hours", 1, "--rate", 22050, "--channels", 1, "--out", book)
    named, many = work / "named.m4b", work / "many.m4b"
    named.write_bytes(chapter_disk.add_chapters(book.read_bytes(), chapter_disk.AAC_CHAPTERS))
    many.write_bytes(chapter_disk.add_chapters(book.read_bytes(), chapter_disk.many_chapters()))
    for disk, names in (("chapters", ("chapters", "up-next")), ("removed", ("up-next",))):
        img = work / f"disk-{disk}.img"
        run(TESTLIB, "--tracks", 10, "--audio", "--seconds", 600,
            "--add", f"{chapter_disk.CHAPTER_TRACK_PATH}={named}", "--add", f"{chapter_disk.MANY_PATH}={many}",
            *(a for n in names for a in ("--add", f"RainbOS/ext/{n}.rbx={work / n}.rbx")), "--out", img)
        chapter_disk.disk(str(img), named.stat().st_size, many.stat().st_size)
    return area


def start(name, script, disk, firmware, work=WORK):
    (work / f"{name}.txt").write_text(script)
    out = work / name
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()
    return subprocess.Popen(
        [str(EMU), "--firmware", str(firmware), "--disk", str(work / f"disk-{disk}.img"), "--board", "0x50013",
         "--quiet", "--power", "battery", "--script", str(work / f"{name}.txt"), "--out", str(out)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


# Below the title bar, whose battery icon changes as the emulator charges.
BODY = range(20, 128)
# SHA-256 of screens below the title bar, from runs whose screenshots were checked by eye: Options with Chapters
# alone; Chapters for "Chapter track", 0:00 Cold Open to 50:00 Credits, with Héllo Wörld, the UTF-16 Sixteen-bit Title
# and the long name cut short as Apple's lists cut it; Chapters for "Database chapters", 0:00 Intro to 8:00 Outro;
# the end of Chapters for "Many chapters", 58:12 Chapter 195 to 59:42 Chapter 200, highlighted; and Up Next's Options,
# Play Next, Play Last and Add to On-The-Go, as its own test records it.
OPTIONS_SCREEN = "448943c6c3a9d4eb5cb28cd9650699e1082a18b9d826857486547fe3b70c480b"
TRACK_SCREEN = "a583b824d8291267f66f373654b01e91114d85739f812f61d9d39d2512611757"
DATABASE_SCREEN = "4d9f86303fb1cac64ce91cf8e86d26ef9e7f0fd571056191dce6c8028eae56c3"
MANY_END_SCREEN = "da027ade36f07b35cd5cb10a3c7be4ed834da8fdd195bfefe2e0de9101c9f6cd"
UP_NEXT_OPTIONS_SCREEN = "06eba5591f0c43c845930ceb9d31207185697218b38c591ae114d8626fb5b46d"


class ChaptersInEmulator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for p in (STOCK, EMU, INSTALLER, TESTLIB):
            if not p.exists():
                raise unittest.SkipTest(f"{p} is missing; see core/test_e2e.py")
        area = build()
        runs = {"track": (TRACK_RUN, "chapters"), "database": (DATABASE_RUN, "chapters"),
                "many": (MANY_RUN, "chapters"), "none": (NONE_RUN, "chapters"), "removed": (REMOVED_RUN, "removed")}
        procs = {name: start(name, script, disk, area) for name, (script, disk) in runs.items()}
        cls.logs = {}
        for name, p in procs.items():
            output = p.communicate()[0]
            log = WORK / name / "run.log"
            cls.logs[name] = output + (log.read_text() if log.exists() else "")

    def screen(self, name, shot):
        return screen_rows((WORK / name / shot).read_bytes(), BODY)

    def seeks(self, name, after, before="end"):
        """The positions Apple's seek moved to between two log lines of a run."""
        log = self.logs[name].split(f" s] {after}\n", 1)[1].split(f" s] {before}\n", 1)[0]
        return [int(line.rsplit("(", 1)[1].rstrip(")")) for line in log.splitlines() if "probe position" in line]

    def elapsed(self, name, shot):
        return now_playing_times(WORK / name / shot)[0]

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_holding_select_on_an_item_with_chapters_opens_options_with_chapters(self):
        self.assertEqual(self.screen("track", "options.png"), OPTIONS_SCREEN)

    def test_a_chapter_track_lists_its_chapters_with_times_and_names(self):
        self.assertEqual(self.screen("track", "chapters.png"), TRACK_SCREEN)

    def test_a_database_list_lists_its_chapters_with_times_and_names(self):
        self.assertEqual(self.screen("database", "chapters.png"), DATABASE_SCREEN)

    def test_chapters_past_the_127th_list_and_play(self):
        self.assertEqual(self.screen("many", "chapters-end.png"), MANY_END_SCREEN)
        start = chapter_disk.many_chapters()[-1][0]
        self.assertEqual(self.seeks("many", "choose last"), [start])
        self.assertIn(self.elapsed("many", "np.png") - start // 1000, range(0, 3))

    def test_choosing_a_chapter_plays_from_its_start(self):
        for name, marker, row, chapters, shot in (
                ("track", "choose 2", 2, chapter_disk.AAC_CHAPTERS, "np-chosen.png"),
                ("track", "choose 4", 4, chapter_disk.AAC_CHAPTERS, "np-chosen2.png"),
                ("database", "choose 3", 3, chapter_disk.DB_CHAPTERS, "np.png")):
            start = chapters[row][0]
            self.assertEqual(self.seeks(name, marker, "next")[:1], [start], marker)
            self.assertIn(self.elapsed(name, shot) - start // 1000, range(0, 3), marker)

    def test_next_from_a_chosen_chapter_goes_where_apples_next_goes(self):
        self.assertEqual(self.seeks("track", "next"), [chapter_disk.AAC_CHAPTERS[5][0]])

    def test_next_and_previous_move_by_database_chapter(self):
        self.assertEqual(self.seeks("database", "next", "previous"), [chapter_disk.DB_CHAPTERS[4][0]])
        self.assertEqual(self.seeks("database", "previous"),
                         [chapter_disk.DB_CHAPTERS[3][0], chapter_disk.DB_CHAPTERS[2][0]])

    def test_an_item_without_chapters_shows_no_chapters_row(self):
        self.assertEqual(self.screen("none", "options.png"), UP_NEXT_OPTIONS_SCREEN)

    def test_with_the_extension_removed_a_hold_is_apples(self):
        self.assertEqual(self.screen("removed", "held.png"), self.screen("removed", "before.png"))


if __name__ == "__main__":
    unittest.main()
