#!/usr/bin/env python3
"""End-to-end check of Chapters on the 4G Color, in rainbow-emu --model color.

    python3 chapters/test_chapters_color.py

The 4G Color's suite: test_chapters.py is the 4G mono's. It builds rainbos-color's core, Chapters and Up Next for
ipod-4g-color, the area with rainbos-color's core/area.py, and the disk test_chapters.py describes, made the same way
by chapter_disk.py: 10 silent songs of 600 s and a podcast playlist, Rainbow Cast's "Chapter track" (an AAC book with a
chapter track of six named chapters), "Database chapters" (an MP3 with a kind 17 list of five) and "Many chapters"
(an AAC book with 200), and Second Show's "No chapters". Then it boots it in rainbow-emu, on battery, with the runs
test_chapters.py describes but art: Album Art is not on the Color, whose own art is Apple's. Each chapter's start is
checked to the ms by a probe after Apple's seek, and Now Playing's counter in the screenshots.

Needs rainbos-color (RAINBOS_COLOR_FIRMWARE, else beside this repository), Apple's Firmware-11.4.2.1, rainbow-emu
and testlib, found as rainbos-color's core/test_e2e.py finds them. Everything it writes goes under
build/chapters-color.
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
sys.path.insert(0, str(HERE))
from firmware import BUILD_EXT, ROOT  # noqa: E402
from paths import DISK_FORMAT, EMU, STOCK, TESTLIB  # noqa: E402
from test_e2e import run, screen_rows  # noqa: E402
import chapter_disk  # noqa: E402
import emu_model  # noqa: E402

WORK = ROOT / "build/chapters-color"
BOOT = "wait 12s\npress select\nwait 1s\nturn 4\nwait 300ms\n"
OPEN = "press select\nwait 2s\n"
BACK = "press menu\nwait 2s\n"
HOLD = "hold select 1500ms\nwait 1s\n"
SETTLE = "wait 6s\n"
DEAD = "turn 4\nwait 300ms\n"


def down(rows):
    return f"turn {5 * rows}\nwait 500ms\n" if rows else ""


# Music's Podcasts row, from the main menu with Music highlighted (Compilations is hidden); Rainbow Cast and Second
# Show.
PODCASTS = 4
TO_SHOWS = OPEN + down(PODCASTS) + OPEN
RAINBOW_CAST = TO_SHOWS + OPEN
SECOND_SHOW = TO_SHOWS + down(1) + OPEN
TRACK, DATABASE, MANY = 0, 1, 2
UP_NEXT_ROWS = 3
# The audio object; its + 0x2778 is the playing position in ms, which 1.2.1's seek 0xc36ec stores at 0xc3794, as
# 3.1.1's 0xa9c14 does at 0xa9cbc, so the probe after it logs each seek's target. On the Color Apple makes it after the
# core has loaded the extensions, so its address is this disk's: r4 at 0xc3798, read over GDB.
AUDIO = {"fat32": 0x11EF433C}.get(DISK_FORMAT)
SEEKS = f"probe-define position {(AUDIO or 0) + 0x2778:#x} w32\nprobe-at 0xc3798 position\n"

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
SONGS = 3
CROSSING_RUN = (BOOT + RAINBOW_CAST + down(DATABASE) + OPEN + "wait 3s\nscreenshot first.png\nwait 120s\n"
                + "screenshot crossed.png\nlog end\n")
PLAIN_RUN = BOOT + SECOND_SHOW + OPEN + "wait 3s\nscreenshot episode.png\nlog end\n"
SONG_RUN = BOOT + OPEN + down(SONGS) + OPEN + down(2) + OPEN + "wait 3s\nscreenshot song.png\nlog end\n"
RUNS = {"track": (TRACK_RUN, "chapters"), "database": (DATABASE_RUN, "chapters"), "many": (MANY_RUN, "chapters"),
        "none": (NONE_RUN, "chapters"), "removed": (REMOVED_RUN, "removed"), "crossing": (CROSSING_RUN, "chapters"),
        "plain": (PLAIN_RUN, "chapters"), "song": (SONG_RUN, "chapters")}


def build(work=WORK):
    """Builds the core, the extensions, the firmware area and the disks under work; returns the area."""
    work.mkdir(parents=True, exist_ok=True)
    area = emu_model.build_area(work)
    for ext in (HERE, HERE.parent / "up-next"):
        run(sys.executable, *BUILD_EXT, "--stock", STOCK, "--out", work, ext)
    book = work / "book.m4b"
    run(TESTLIB, "m4b", "--hours", 1, "--rate", 22050, "--channels", 1, "--out", book)
    named, many = work / "named.m4b", work / "many.m4b"
    named.write_bytes(chapter_disk.add_chapters(book.read_bytes(), chapter_disk.AAC_CHAPTERS))
    many.write_bytes(chapter_disk.add_chapters(book.read_bytes(), chapter_disk.many_chapters()))
    for name, names in (("chapters", ("chapters", "up-next")), ("removed", ("up-next",))):
        img, db = work / f"disk-{name}.img", work / f"iTunesDB-{name}"
        args = ("--tracks", 10, "--audio", "--seconds", 600,
                "--add", f"{chapter_disk.CHAPTER_TRACK_PATH}={named}", "--add", f"{chapter_disk.MANY_PATH}={many}",
                *(a for n in names for a in ("--add", f"RainbOS/ext/{n}.rbx={work / n}.rbx")))
        run(TESTLIB, *args, "--db", db, "--out", img)
        db.write_bytes(chapter_disk.database(db.read_bytes(), named.stat().st_size, many.stat().st_size))
        run(TESTLIB, *args, "--itunesdb", db, "--out", img)
    return area


def start(name, script, disk, firmware, work=WORK):
    (work / f"{name}.txt").write_text(script)
    out = work / name
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()
    return subprocess.Popen(
        [str(EMU), "--firmware", str(firmware), "--disk", str(work / f"disk-{disk}.img"), *emu_model.EMU_ARGS,
         "--quiet", "--power", "battery", "--script", str(work / f"{name}.txt"), "--out", str(out)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


# Below the title bar, whose battery icon changes as the emulator charges.
BODY = range(22, 176)
# SHA-256 of screens below the title bar, from runs whose screenshots were checked by eye: Options with Chapters
# alone; Chapters for "Chapter track", 0:00 Cold Open to 50:00 Credits; Chapters for "Database chapters", 0:00 Intro to
# 8:00 Outro; the end of Chapters for "Many chapters", to 59:42 Chapter 200, highlighted; and Up Next's Options, as
# test_up_next_color.py records it.
OPTIONS_SCREEN = "2931bc664f6fae3e6b6f5c5962b79878adcb9f8978c0b42f790a0bfc23408aa9"
TRACK_SCREEN = "14036b8348764312854d6bd77d22cee80c29d83d5dbe903dee83201ed02adf19"
DATABASE_SCREEN = "5e534b8bc46d1ac047aefa29b266dd39469cae094f35d4e8f7431f48852eaa02"
MANY_END_SCREEN = "526c943ea526bdfb1d61ffc699dbabd5bf9ee9d7a82ab04c50ddc1f1c6618bcc"
UP_NEXT_OPTIONS_SCREEN = "f3ee809ab86ce84a375655aaae1f7f4e72204cdf707e8e73746075eecbd6d889"
# Now Playing's counter, the rows it takes at the top left, by what it reads, checked by eye; "song" is Apple's
# "3 of 10" for Junfa.
COUNTER = range(28, 45)
COUNTERS = {
    "1 of 1": "45614f90eaa6fb84dd03a344199f8bf3090d9df29ad5bedd2247f0b013a8c9b1",
    "song": "931fbfac42aba270717f76db8bb5b50e865cca9777f476f635a5a7489d7772dc",
    "Ch 1 of 5": "8b4f26d6a77fa1b331607ce48fb8e41e495414a9892f5341f9670dd3e4bab993",
    "Ch 2 of 5": "b95a6a5dc9593eaa9c5417cbac86d2413c7e90c0cb88a9abdc370f7e61d1e61c",
    "Ch 3 of 5": "c99b1bff9698f423bd5bb4fb87f23f04a1d7c21e0210cf011ae6bf9968977b7f",
    "Ch 4 of 5": "3d736579476c8ff06bda8e7c3003cb18883bc2066289948fa6a7a83d841a8e9d",
    "Ch 5 of 5": "7a73c5820c4afad481cf327727f77208f83b85a51a72293750e2c5944579925b",
    "Ch 3 of 6": "4117cc1ecf97e9920fbd524cb098812a30ef1dc41b8319bbe095da7b750359b9",
    "Ch 5 of 6": "b799558485feabe5826dd4b82cbc656d136ef34d88ef8e3a6ef0f41894ad5108",
}
# Apple's chapter getter stops at 127 chapters, so "Many chapters" counts its chapters only with the core's long
# audiobook fixes, which RainbOS 4G's core carries as AUDIOBOOK_FIXES and the Color's gets in ticket 0235. Without them
# Now Playing keeps Apple's "1 of 1" for it, though the list and the seek to Chapter 200 work.
AUDIOBOOK_FIXES = hasattr(emu_model.core_build, "AUDIOBOOK_FIXES")


class ChaptersOnTheColor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for p in emu_model.NEEDS:
            if not p.exists():
                raise unittest.SkipTest(f"{p} is missing; see rainbos-color's core/test_e2e.py")
        if AUDIO is None:
            raise unittest.SkipTest(f"the audio object's address on {DISK_FORMAT} disks is not measured")
        # CHAPTERS_REUSE=1 checks the runs already in build/chapters-color.
        if not os.environ.get("CHAPTERS_REUSE"):
            area = build()
            procs = {name: start(name, script, disk, area) for name, (script, disk) in RUNS.items()}
        cls.logs = {}
        for name in RUNS:
            output = procs[name].communicate()[0] if not os.environ.get("CHAPTERS_REUSE") else ""
            log = WORK / name / "run.log"
            cls.logs[name] = output + (log.read_text() if log.exists() else "")

    def screen(self, name, shot):
        return screen_rows((WORK / name / shot).read_bytes(), BODY)

    def seeks(self, name, after, before="end"):
        """The positions Apple's seek moved to between two log lines of a run."""
        log = self.logs[name].split(f" s] {after}\n", 1)[1].split(f" s] {before}\n", 1)[0]
        return [int(line.rsplit("(", 1)[1].rstrip(")")) for line in log.splitlines() if "probe position" in line]

    def counter(self, name, shot):
        return screen_rows((WORK / name / shot).read_bytes(), COUNTER)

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
        self.assertEqual(self.seeks("many", "choose last"), [chapter_disk.many_chapters()[-1][0]])

    def test_choosing_a_chapter_plays_from_its_start(self):
        for name, marker, row, chapters in (("track", "choose 2", 2, chapter_disk.AAC_CHAPTERS),
                                            ("track", "choose 4", 4, chapter_disk.AAC_CHAPTERS),
                                            ("database", "choose 3", 3, chapter_disk.DB_CHAPTERS)):
            self.assertEqual(self.seeks(name, marker, "next")[:1], [chapters[row][0]], marker)

    def test_next_from_a_chosen_chapter_goes_where_apples_next_goes(self):
        self.assertEqual(self.seeks("track", "next"), [chapter_disk.AAC_CHAPTERS[5][0]])

    def test_next_and_previous_move_by_database_chapter(self):
        self.assertEqual(self.seeks("database", "next", "previous"), [chapter_disk.DB_CHAPTERS[4][0]])
        self.assertEqual(self.seeks("database", "previous"),
                         [chapter_disk.DB_CHAPTERS[3][0], chapter_disk.DB_CHAPTERS[2][0]])

    def test_an_item_without_chapters_shows_no_chapters_row(self):
        self.assertEqual(self.screen("none", "options.png"), UP_NEXT_OPTIONS_SCREEN)

    def test_the_counter_reads_the_chosen_chapter_and_follows_next_and_previous(self):
        for name, shot, text in (("database", "np.png", "Ch 4 of 5"), ("database", "next.png", "Ch 5 of 5"),
                                 ("database", "previous.png", "Ch 3 of 5"), ("track", "np-chosen.png", "Ch 3 of 6"),
                                 ("track", "np-chosen2.png", "Ch 5 of 6")):
            self.assertEqual(self.counter(name, shot), COUNTERS.get(text), f"{name} {shot}: {text}")
        if AUDIOBOOK_FIXES:
            self.assertNotEqual(self.counter("many", "np.png"), COUNTERS["1 of 1"])
        else:
            self.assertEqual(self.counter("many", "np.png"), COUNTERS["1 of 1"])

    def test_the_counter_changes_as_playback_crosses_a_chapter(self):
        self.assertEqual(self.counter("crossing", "first.png"), COUNTERS.get("Ch 1 of 5"))
        self.assertEqual(self.counter("crossing", "crossed.png"), COUNTERS.get("Ch 2 of 5"))

    def test_an_episode_without_chapters_and_a_song_keep_apples_counter(self):
        self.assertEqual(self.counter("plain", "episode.png"), COUNTERS.get("1 of 1"))
        self.assertEqual(self.counter("song", "song.png"), COUNTERS.get("song"))

    def test_with_the_extension_removed_a_hold_is_apples(self):
        self.assertEqual(self.screen("removed", "held.png"), self.screen("removed", "before.png"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
