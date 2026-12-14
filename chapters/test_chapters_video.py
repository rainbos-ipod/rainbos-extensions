#!/usr/bin/env python3
"""End-to-end check of Chapters on the iPod Video in rainbow-emu (ticket 0260).

    RAINBOS_MODEL=ipod-video-5g python3 chapters/test_chapters_video.py
    RAINBOS_MODEL=ipod-video-5-5g python3 chapters/test_chapters_video.py

The Video's counterpart of test_chapters.py, for the model RAINBOS_MODEL names; it skips for any other.
videotest.py says what it needs. The disk is test_chapters.py's: 10 silent songs of 600 s rewritten by
chapter_disk.py with a podcast playlist, Rainbow Cast's episodes "Chapter track" (an AAC book with a chapter track of
six named chapters), "Database chapters" (an MP3 with a kind 17 list of five) and "Many chapters" (an AAC book with
200), and Second Show's "No chapters". 1.3's player reads no chapter track, so Next on the books is Apple's; the
extension lists their chapters from the file and shows the chapter in Now Playing's counter itself. The runs:

- track: holds Select on "Chapter track" with nothing playing, opens Chapters and chooses the third chapter, which
  opens Now Playing; goes back, holds again while it plays and chooses the fifth.
- database: plays "Database chapters" from its row, goes back, holds Select on it, opens Chapters and chooses the
  fourth chapter; presses Next, then Previous twice, which 1.3 takes to the next and previous chapters.
- many: holds Select on "Many chapters", opens Chapters, goes to its last row and chooses it.
- none: holds Select on "No chapters", which has none, so the hold is Apple's add to On-The-Go; removed: the same on
  the disk without Chapters.
- crossing: plays "Database chapters" from its row and lets it play past its second chapter's start, at 2:00.
- plain: plays "No chapters"; plain-removed: the same without Chapters, for Apple's counter.

Now Playing's elapsed time is read off the screenshots, as rainbos-video's core/test_audiobooks.py reads it.
Everything it writes goes under build/chapters-<model>.
"""

import hashlib
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
from videotest import BOOT, MODEL, ROOT, TESTLIB, build, clean, emulate, png_pixels, run, skip_unless_video  # noqa: E402
import chapter_disk  # noqa: E402

WORK = ROOT / f"build/chapters-{MODEL}"

OPEN = "press select\nwait 1500ms\n"
BACK = "press menu\nwait 2s\n"
HOLD = "hold select 1500ms\nwait 1s\n"
TOP = "turn -40\nwait 300ms\n"
PLAYING = "wait 4s\n"


def down(rows):
    """Moves the highlight of a list down: four wheel positions a row."""
    return f"turn {4 * rows}\nwait 500ms\n" if rows else ""


# Music's Podcasts row, from the main menu with Music highlighted; Rainbow Cast and Second Show.
PODCASTS = 4
TO_SHOWS = OPEN + TOP + down(PODCASTS) + OPEN
RAINBOW_CAST = TO_SHOWS + OPEN
SECOND_SHOW = TO_SHOWS + down(1) + OPEN
TRACK, DATABASE, MANY = 0, 1, 2

TRACK_RUN = (BOOT + RAINBOW_CAST + HOLD + "screenshot options.png\n" + OPEN + "screenshot chapters.png\n" + down(2)
             + OPEN + PLAYING + "screenshot np-chosen.png\n" + BACK + HOLD + OPEN + down(4) + OPEN + PLAYING
             + "screenshot np-chosen2.png\n")
DATABASE_RUN = (BOOT + RAINBOW_CAST + down(DATABASE) + OPEN + PLAYING + BACK + HOLD + OPEN
                + "screenshot chapters.png\n" + down(3) + OPEN + "wait 2s\nscreenshot np.png\n"
                + "press next\nwait 2s\nscreenshot next.png\npress previous\nwait 300ms\npress previous\nwait 2s\n"
                + "screenshot previous.png\n")
MANY_RUN = (BOOT + RAINBOW_CAST + down(MANY) + HOLD + OPEN + "screenshot chapters.png\nturn 1100\nwait 3s\n"
            + "screenshot chapters-end.png\n" + OPEN + PLAYING + "screenshot np.png\n")
NONE_RUN = BOOT + SECOND_SHOW + "screenshot before.png\n" + HOLD + "screenshot held.png\n"
CROSSING_RUN = (BOOT + RAINBOW_CAST + down(DATABASE) + OPEN + "wait 3s\nscreenshot first.png\nwait 120s\n"
                + "screenshot crossed.png\n")
PLAIN_RUN = BOOT + SECOND_SHOW + OPEN + "wait 3s\nscreenshot episode.png\n"

# Now Playing's counter at the top left, and a list's rows below the title bar.
COUNTER = (range(30, 62), range(0, 160))
BODY = range(24, 240)

# SHA-256 of the counter's pixels, recorded from runs whose screenshots were checked by eye, by what it reads.
COUNTERS = {
    "Ch 3 of 6": "8b59deffdeffe733f8e86fe3b08037ac5cd8fbb13b0d1c2ec5150b2f8e88f3fc",
    "Ch 5 of 6": "0fc6e05eb10ad85191d8f96345cd304aa46c88e36ae47af5484766b8aa97c9d8",
    "Ch 4 of 5": "dfce345fa9aaf234d22c1343876010756f278452f0d88923f52d9235fab2b72b",
    "Ch 5 of 5": "cee1b62875531d60fa63b77c2182e0a124b994b81638851882f3878ac278e50c",
    "Ch 3 of 5": "d47e0d1ee10e9d1a7b56ae0fb132b44a216619ac60b52055adcc0c8262a5fe71",
    "Ch 200 of 200": "53984326887520d9b99b9cde7d50331fc3e05d7e74fea508ff905f0f738b95b3",
    "Ch 1 of 5": "c9dfab863984ee7dcc2bae88f68b28ca4bad05c8d250fc71c26a3aa343d3eb9e",
    "Ch 2 of 5": "c5bc131a13e4473e1069dca81a62a73166ce2842b1f22d8581c63b785f8f098b",
}
# SHA-256 of the screens below the title bar, recorded the same way: Options with Chapters alone; Chapters of the
# chapter track, "0:00 Cold Open" to "50:00 Credits" with the long fifth name cut short; Chapters of the database
# list, "0:00 Intro" to "8:00 Outro"; the 200 chapters' first nine rows and last nine, "57:18 Chapter 192" to "59:42
# Chapter 200" highlighted.
OPTIONS_SCREEN = "9b0c7ee7f8e30d250de3eff3415aff105c939a8087a9fa6c6011e0cd316b099e"
TRACK_CHAPTERS_SCREEN = "0f5efcfc45eb49c739663dc33b534c79c8815e7d3003e584ff72e158a0720a7e"
DATABASE_CHAPTERS_SCREEN = "3c8dfb0ebfa05cedc3bd1733e4cbc19478cbd718eaa87c382be1cc7f03f592eb"
MANY_SCREEN = "c66c11f67f0d5735a200fc68e910a5edd89ac6923aeed5c5f1bbd7735f2769db"
MANY_END_SCREEN = "dfce4d0e8196cbe5787bd2311fdc175dfaa93c152079a663c8fc5488cb6f0cc4"


def area_hash(png, rows, columns=None):
    pixels, channels = png_pixels(png.read_bytes())
    return hashlib.sha256(b"".join(
        pixels[y] if columns is None else pixels[y][columns.start * channels:columns.stop * channels]
        for y in rows)).hexdigest()


def now_playing_times(png):
    from test_audiobooks import now_playing_times as times  # rainbos-video's core/test_audiobooks.py
    return times(png)


class ChaptersOnTheVideo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        skip_unless_video()
        image = build(WORK, (HERE,))
        book = WORK / "book.m4b"
        run(TESTLIB, "m4b", "--hours", 1, "--rate", 22050, "--channels", 1, "--out", book)
        named, many = WORK / "named.m4b", WORK / "many.m4b"
        named.write_bytes(chapter_disk.add_chapters(book.read_bytes(), chapter_disk.AAC_CHAPTERS))
        many.write_bytes(chapter_disk.add_chapters(book.read_bytes(), chapter_disk.many_chapters()))
        book.unlink()

        def disk(name, ext):
            img, db = WORK / f"disk-{name}.img", WORK / f"iTunesDB-{name}"
            args = ("--tracks", 10, "--audio", "--seconds", 600, "--add", f"{chapter_disk.CHAPTER_TRACK_PATH}={named}",
                    "--add", f"{chapter_disk.MANY_PATH}={many}",
                    *(("--add", f"RainbOS/ext/chapters.rbx={WORK / 'chapters.rbx'}") if ext else ()))
            run(TESTLIB, *args, "--db", db, "--out", img)
            db.write_bytes(chapter_disk.database(db.read_bytes(), named.stat().st_size, many.stat().st_size))
            run(TESTLIB, *args, "--itunesdb", db, "--out", img)
            return img.name

        ext, removed = disk("chapters", True), disk("removed", False)
        cls.logs, cls.loads = emulate(WORK, image, {
            "track": (ext, TRACK_RUN), "database": (ext, DATABASE_RUN), "many": (ext, MANY_RUN),
            "none": (ext, NONE_RUN), "removed": (removed, NONE_RUN), "crossing": (ext, CROSSING_RUN),
            "plain": (ext, PLAIN_RUN), "plain-removed": (removed, PLAIN_RUN)})

    @classmethod
    def tearDownClass(cls):
        clean(WORK)

    def shot(self, name, shot):
        return WORK / name / shot

    def body(self, name, shot):
        return area_hash(self.shot(name, shot), BODY)

    def counter(self, name, shot):
        return area_hash(self.shot(name, shot), *COUNTER)

    def assertPlaysFrom(self, name, shot, start, counter):
        elapsed, _ = now_playing_times(self.shot(name, shot))
        self.assertIsNotNone(elapsed, f"{name}/{shot}: no time read")
        self.assertTrue(start <= elapsed <= start + 10, f"{name}/{shot}: {elapsed} s, not from {start} s")
        self.assertEqual(self.counter(name, shot), COUNTERS[counter], f"{name}/{shot}: not {counter}")

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_the_extension_loads(self):
        for name in ("track", "database", "many"):
            with self.subTest(name):
                self.assertIn("LOAD CHAPTERS.RBX", self.loads[name].upper())
                self.assertNotIn("refuse", self.loads[name])
                self.assertNotIn("chapters:", self.loads[name])

    def test_holding_select_on_an_item_with_chapters_opens_options_with_chapters(self):
        self.assertEqual(self.body("track", "options.png"), OPTIONS_SCREEN)

    def test_chapters_lists_a_chapter_tracks_and_a_database_lists_chapters(self):
        self.assertEqual(self.body("track", "chapters.png"), TRACK_CHAPTERS_SCREEN)
        self.assertEqual(self.body("database", "chapters.png"), DATABASE_CHAPTERS_SCREEN)

    def test_choosing_a_chapter_plays_from_its_start_whether_or_not_the_item_played(self):
        self.assertPlaysFrom("track", "np-chosen.png", 900, "Ch 3 of 6")
        self.assertPlaysFrom("track", "np-chosen2.png", 2400, "Ch 5 of 6")
        self.assertPlaysFrom("database", "np.png", 360, "Ch 4 of 5")

    def test_the_counter_follows_next_and_previous(self):
        self.assertPlaysFrom("database", "next.png", 480, "Ch 5 of 5")
        self.assertPlaysFrom("database", "previous.png", 240, "Ch 3 of 5")

    def test_all_200_chapters_list_and_the_last_plays(self):
        self.assertEqual(self.body("many", "chapters.png"), MANY_SCREEN)
        self.assertEqual(self.body("many", "chapters-end.png"), MANY_END_SCREEN)
        self.assertPlaysFrom("many", "np.png", 3582, "Ch 200 of 200")

    def test_the_counter_changes_as_playback_crosses_into_the_next_chapter(self):
        self.assertEqual(self.counter("crossing", "first.png"), COUNTERS["Ch 1 of 5"])
        self.assertEqual(self.counter("crossing", "crossed.png"), COUNTERS["Ch 2 of 5"])

    def test_an_item_without_chapters_keeps_apples_hold_and_counter(self):
        self.assertEqual(self.body("none", "held.png"), self.body("removed", "held.png"))
        self.assertEqual(self.body("none", "held.png"), self.body("none", "before.png"))
        self.assertEqual(self.counter("plain", "episode.png"), self.counter("plain-removed", "episode.png"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
