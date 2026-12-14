#!/usr/bin/env python3
"""End-to-end check of Chapters in rainbow-emu.

    python3 chapters/test_chapters.py

Builds the core, Chapters, Up Next and Album Art, a firmware area with the core, and a testlib disk of 10 silent songs of 600 s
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
- crossing: plays "Database chapters" from its row and lets it play past its second chapter's start, at 2:00.
- plain and song: play "No chapters", and the song "Junfa" from Music > Songs.
- art: a disk with Album Art too and its covers.bin: plays "Database chapters" and presses Select twice, for Apple's
  chapter title and show notes screens.

A probe after Apple's seek logs each position it moves to, so the test checks each chapter's start to the ms. Now
Playing's counter (ticket 0141) is checked in the screenshots: the chapter after a choice, Next, Previous and the
crossing, and Apple's counter for the episode without chapters and the song.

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
sys.path.insert(0, str(HERE.parent))
from firmware import BUILD_EXT, CORE, ROOT  # noqa: E402
sys.path.insert(0, str(HERE))
from paths import DISK_FORMAT, EMU, INSTALLER, STOCK, TESTLIB  # noqa: E402
from test_e2e import AREA_BYTES, run, screen_rows  # noqa: E402
from test_audiobooks import now_playing_times  # noqa: E402
import chapter_disk  # noqa: E402

WORK = Path(os.environ.get("CHAPTERS_WORK", ROOT / "build/chapters-test"))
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
# of a format here; its + 0x2778 is the playing position in ms, which the seek 0xa9c14 stores at 0xa9cbc, so the probe
# after it logs each seek's target. Next and Previous to a chapter seek through the same call. On HFS+ Apple's file
# system takes 108,948 more bytes of heap first; that address is r4 at 0xa9cc0, read over GDB.
AUDIO = {"fat32": 0x11F377D4, "hfs": 0x11F1CE40}[DISK_FORMAT]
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
# The counter (ticket 0141): "Database chapters" played from its row, at its start and after the crossing at 2:00;
# "No chapters", and a song, which keep Apple's counter.
SONGS = 3
CROSSING_RUN = (BOOT + RAINBOW_CAST + down(DATABASE) + OPEN + "wait 3s\nscreenshot first.png\nwait 120s\n"
                + "screenshot crossed.png\nlog end\n")
PLAIN_RUN = BOOT + SECOND_SHOW + OPEN + "wait 3s\nscreenshot episode.png\nlog end\n"
# Songs lists the episodes too, sorted with the songs; its third row is the song "Junfa".
SONG_RUN = BOOT + OPEN + down(SONGS) + OPEN + down(2) + OPEN + "wait 3s\nscreenshot song.png\nlog end\n"
# With Album Art too: Now Playing, and Apple's chapter title and show notes at the first and second Select.
ART_RUN = (BOOT + RAINBOW_CAST + down(DATABASE) + OPEN + "wait 3s\nscreenshot np.png\npress select\nwait 1s\n"
           + "screenshot chapter.png\npress select\nwait 1s\nscreenshot notes.png\nlog end\n")


def build(work=WORK):
    """Builds the core, the extensions, the firmware area and the disks under work; returns the area."""
    work.mkdir(parents=True, exist_ok=True)
    run(sys.executable, CORE / "build.py", "--stock", STOCK, "--out", work / "core")
    for ext in (HERE, HERE.parent / "up-next", HERE.parent / "album-art"):
        run(sys.executable, *BUILD_EXT, "--stock", STOCK, "--out", work, ext)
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
    def disk(name, names, extra=()):
        img, db = work / f"disk-{name}.img", work / f"iTunesDB-{name}"
        args = ("--tracks", 10, "--audio", "--seconds", 600, *(("--covers",) if name == "art" else ()),
                "--add", f"{chapter_disk.CHAPTER_TRACK_PATH}={named}", "--add", f"{chapter_disk.MANY_PATH}={many}",
                *(a for n in names for a in ("--add", f"RainbOS/ext/{n}.rbx={work / n}.rbx")), *extra)
        run(TESTLIB, *args, "--db", db, "--out", img)
        db.write_bytes(chapter_disk.database(db.read_bytes(), named.stat().st_size, many.stat().st_size))
        run(TESTLIB, *args, "--itunesdb", db, "--out", img)
        return img

    disk("chapters", ("chapters", "up-next"))
    disk("removed", ("up-next",))
    # With covers, so that the episodes' album has art, and Album Art's covers.bin, which the installer writes from
    # the songs before chapter_disk.py makes them episodes; the album stays the same, so its art does.
    art = ("chapters", "up-next", "album-art")
    volume = work / "art-volume"
    shutil.rmtree(volume, ignore_errors=True)
    img = work / "disk-art.img"
    run(TESTLIB, "--tracks", 10, "--audio", "--seconds", 600, "--covers", "--out", img)
    run(TESTLIB, "export", img, volume)
    run(INSTALLER, "covers", "--volume", volume)
    disk("art", art, ("--add", f"RainbOS/art/covers.bin={volume / 'RainbOS/art/covers.bin'}"))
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
# Now Playing's counter, the rows it takes at the top left, by what it reads, checked by eye; "song" is Apple's
# "3 of 10" for Junfa.
COUNTER = range(20, 34)
COUNTERS = {
    "1 of 1": "34c7ddb1a8ba66c47662a09434ea10af520676a1814542af6f956e5873429106",
    "song": "0cca3736ccaa7ae52fe0767f71efd3be5f842f626d834d75af6038e11e174a72",
    "Ch 1 of 5": "ef46f6db0d86005cab0edea4f182e5ce6875891ce0433a34d3fe9cb4a7793b73",
    "Ch 2 of 5": "ee8dbb3b35509b4d26482f1a9ebb2179b76cdec0a395d3b773b76ce5c5bdd8be",
    "Ch 3 of 5": "fc7a87759ff3cebef26ea09004290fe27bb1364eb1af2ca451ef6a9735f67e5b",
    "Ch 4 of 5": "28008d0d0b343baef20a387db7a2ae510036c990fe6d3d85ccd3f56903ec83c5",
    "Ch 5 of 5": "b4e0956ca9b6564a73c335a267cd39ed39162e11ac2c2ff59203ba275bef287c",
    "Ch 3 of 6": "2f4eb178f6edd34262b779878d932ed18fa8e351276e898bf83ed3a0ed4827f6",
    "Ch 5 of 6": "8e5a284bb7fce9902083fbc3613276b399839b3177b6cee573648eab752c442d",
    "Ch 200 of 200": "009716431148b46a5cf5d21bcb95f4b5488b1cedab9e45db271edb4958069614",
}
# With Album Art, below the counter: Apple's podcast Now Playing of "Database chapters", the title, the album and the
# release date, on which Album Art draws no art, as its lines are other views than the song Now Playing's; the
# chapter title screen, "Intro" above the bar; and the show notes.
ART_BODY = range(34, 128)
ART_SCREENS = {
    "np.png": "19c3d70d9e7e5e234205399f07137d3c49635203cd39671b920a899e0b3c216b",
    "chapter.png": "c2716ddbc90a20beb7409f4ee96364735b7c9df4b81e90d9844ce044d97bafd0",
    "notes.png": "de496604ae0ecc2a84e30ee3b7d93cbe159e27fbaaf5167400e6f7bcf654d51b",
}


class ChaptersInEmulator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for p in (STOCK, EMU, INSTALLER, TESTLIB):
            if not p.exists():
                raise unittest.SkipTest(f"{p} is missing; see core/test_e2e.py")
        area = build()
        runs = {"track": (TRACK_RUN, "chapters"), "database": (DATABASE_RUN, "chapters"),
                "many": (MANY_RUN, "chapters"), "none": (NONE_RUN, "chapters"), "removed": (REMOVED_RUN, "removed"),
                "crossing": (CROSSING_RUN, "chapters"), "plain": (PLAIN_RUN, "chapters"), "song": (SONG_RUN, "chapters"), "art": (ART_RUN, "art")}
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

    def counter(self, name, shot):
        return screen_rows((WORK / name / shot).read_bytes(), COUNTER)

    def test_the_counter_reads_the_chosen_chapter_and_follows_next_and_previous(self):
        for name, shot, text in (("database", "np.png", "Ch 4 of 5"), ("database", "next.png", "Ch 5 of 5"),
                                 ("database", "previous.png", "Ch 3 of 5"), ("track", "np-chosen.png", "Ch 3 of 6"),
                                 ("track", "np-chosen2.png", "Ch 5 of 6"), ("many", "np.png", "Ch 200 of 200")):
            self.assertEqual(self.counter(name, shot), COUNTERS.get(text), f"{name} {shot}: {text}")

    def test_the_counter_changes_as_playback_crosses_a_chapter(self):
        self.assertEqual(self.counter("crossing", "first.png"), COUNTERS.get("Ch 1 of 5"))
        self.assertEqual(self.counter("crossing", "crossed.png"), COUNTERS.get("Ch 2 of 5"))

    def test_an_episode_without_chapters_and_a_song_keep_apples_counter(self):
        self.assertEqual(self.counter("plain", "episode.png"), COUNTERS.get("1 of 1"))
        self.assertEqual(self.counter("song", "song.png"), COUNTERS.get("song"))

    def test_with_album_art_the_counter_chapter_title_and_show_notes_show(self):
        self.assertEqual(self.counter("art", "np.png"), COUNTERS.get("Ch 1 of 5"))
        for shot in ("np.png", "chapter.png", "notes.png"):
            self.assertEqual(screen_rows((WORK / "art" / shot).read_bytes(), ART_BODY), ART_SCREENS.get(shot), shot)

    def test_with_the_extension_removed_a_hold_is_apples(self):
        self.assertEqual(self.screen("removed", "held.png"), self.screen("removed", "before.png"))


if __name__ == "__main__":
    unittest.main()
