#!/usr/bin/env python3
"""End-to-end check of Up Next on the iPod 3G, in rainbow-emu --model 3g.

    python3 up-next/test_up_next_3g.py

The 3G's suite: test_up_next.py is the 4G mono's, whose runs this one follows with 2.3's menus and touch wheel. It
builds rainbos-3g's core and Up Next for the 3G, the area with rainbos-3g's core/area.py, and testlib disks of 20
silent songs of 70 s, with Up Next and with no extension, and boots them at once:

- queue: plays Elwyn from Songs, then holds Select on Kelor Elvelven and chooses Play Next, on Lumros Mornes and
  chooses Play Last, and on Ñois Faor and chooses Play Next. It opens Up Next, then Now Playing, and presses Next
  three times.
- references: plays Fanesis Morlo, Kelor Elvelven, Lumros Mornes and Ñois Faor from Songs, for their Now Playing.
- song-end: plays Elwyn, chooses Play Next for Kelor Elvelven, and lets Elwyn play to its end.
- album: plays the first song of the album Junel Lobri from Albums, then holds Select on the album Wyngorbri Junan
  and chooses Play Next; opens the album and Up Next.
- otg: holds Select on Kelor Elvelven with nothing playing, then plays Léren, holds Select on Lumros Mornes and
  chooses Add to On-The-Go, and opens On-The-Go.
- cancel: plays Elwyn, holds Select on Up Next's first row, leaves Options with Menu and the question with Cancel,
  and opens Up Next again.
- clear-end: plays Elwyn, opens Up Next and clears it, opens it again and Now Playing, and lets Elwyn play to its
  end. list-end does the same from the last song of Songs, for what the player does at the end of a list.
- artist-next: plays Elwyn, holds Select on the artist Yarfapa Dunpa in Artists, leaves Options with Menu, holds
  again and chooses Play Next; opens the artist's songs and Up Next.
- removed and stock: the disk without the extension, on the core and on Apple's firmware: plays Elwyn, holds Select
  on Kelor Elvelven and opens On-The-Go.

Screens are compared with each other, not with recorded hashes, apart from Options, the question and an empty list,
whose hashes were recorded from runs checked by eye. Needs rainbos-3g (RAINBOS_3G_FIRMWARE, else beside this
repository), Apple's Firmware-2.2.3, rainbow-emu and testlib, found as rainbos-3g's core/test_e2e.py finds them.
Everything it writes goes under build/up-next-3g.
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
from test_e2e import build_area, png_pixels, run, screen_rows  # noqa: E402

WORK = Path(os.environ.get("UP_NEXT_WORK", ROOT / "build/up-next-3g"))
TRACKS = 20
SECONDS = 70
# Below the title bar, whose battery icon moves; Now Playing's title, artist and album lines, and its "1 of 20"; a
# list's rows, 18 pixels high from y 20, six showing, and the columns left of arrows, speaker and scroll bar.
BODY = range(20, 128)
NOW_PLAYING_TRACK = range(38, 88)
NOW_PLAYING_POSITION = range(22, 33)
ROW_TOP, ROW_HEIGHT, ROWS, ROW_COLUMNS = 20, 18, 6, range(0, 130)
# Where 2.3's audio object stores a new playing entry at + 0x2a8, once each time another song starts (3.1.1's
# 0xa9210), and where it clears it when playback stops (3.1.1's 0xa9424).
PLAYING_STORE = 0xB9440
PLAYING_CLEAR = 0xB906C

# Choose English. The main menu has Music highlighted.
BOOT = "wait 4s\npress select\nwait 1s\n"
OPEN = "press select\nwait 1500ms\n"
BACK = "press menu\nwait 1500ms\n"
HOLD = "hold select 1500ms\nwait 1500ms\n"
# After a song starts, Apple reads ahead through the next songs' files before the interface takes input again.
SETTLE = "wait 10s\n"
# The last row of a menu, of Songs or a queue's Up Next, and of the artist's 40 songs in Up Next; the top of a menu.
END = "turn 60 1 30ms\nwait 1s\n"
LAST = "turn 150 1 30ms\nwait 1s\n"
LAST_40 = "turn 270 1 30ms\nwait 1s\n"
TOP = "turn -60 1 30ms\nwait 1s\n"


def rows(n):
    """Moves the highlight n rows, a turn of six positions a row, slowly enough that 2.3 does not speed it up. 2.3
    sometimes does not move for the first turn against the wheel's last direction and moves two rows for the next
    (E), so the scripts move down, and up only two rows or more or to the top, and were checked by eye."""
    return f"turn {6 if n > 0 else -6} 1 30ms\nwait 700ms\n" * abs(n)


# One row down after Menu, where the first turn does not move: three down and two up, each of which moves as many.
ONE_MORE = rows(3) + rows(-2)


# Options' rows. Each closes Options.
PLAY_NEXT = OPEN
PLAY_LAST = rows(1) + OPEN
ADD_TO_OTG = rows(2) + OPEN
# Songs, in Songs' order: Elwyn, Fanesis Morlo, Junfa, Kelor Elvelven, Léren, Lumros Mornes, Müorlo, Ñois Faor.
ELWYN, FANESIS, KELOR, LEREN, LUMROS, NOIS = 0, 1, 3, 4, 5, 7
# Rows of Music and Albums.
ARTISTS, ALBUMS, SONGS = 1, 2, 3
JUNEL_LOBRI, WYNGORBRI_JUNAN = 1, 3
# From the main menu, with Music highlighted: Music, Songs, and Elwyn, which opens Now Playing; then back to Songs,
# with Elwyn highlighted.
PLAY_ELWYN = OPEN + rows(SONGS) + OPEN + OPEN + "screenshot np-start.png\n" + SETTLE + BACK
# From a list in Music: Music, and its last item, Up Next.
UP_NEXT = BACK + END + OPEN
# From a list in Music: the main menu, and its last item, Now Playing.
NOW_PLAYING = BACK + BACK + END + OPEN
# From a list in Music: Music, Playlists, and its last, On-The-Go.
ON_THE_GO = BACK + TOP + OPEN + END + OPEN
PROBES = f"probe-define heap 0x28380504 w32\nprobe-at {PLAYING_STORE:#x} heap\nprobe-at {PLAYING_CLEAR:#x} heap\n"

QUEUE = (PROBES + BOOT + PLAY_ELWYN + "log adds\n"
         + rows(KELOR) + HOLD + "screenshot options.png\n" + PLAY_NEXT + "screenshot closed.png\n"
         + rows(LUMROS - KELOR) + HOLD + PLAY_LAST
         + rows(NOIS - LUMROS) + HOLD + PLAY_NEXT
         + UP_NEXT + "screenshot up-next.png\n" + LAST + "screenshot up-next-end.png\n"
         + NOW_PLAYING + "screenshot np-after.png\nlog next\n"
         + "".join(f"press next\n{SETTLE}screenshot np-next{i}.png\n" for i in (1, 2, 3)) + "log end\n")
SONG_END = (PROBES + BOOT + PLAY_ELWYN + rows(KELOR) + HOLD + PLAY_NEXT + NOW_PLAYING + "log next\n"
            + f"wait {SECONDS}s\nscreenshot np-end.png\nlog end\n")
REFERENCES = (BOOT + OPEN + rows(SONGS) + OPEN
              + "".join(rows(n - m) + OPEN + SETTLE + f"screenshot ref{n}.png\n" + BACK
                        for m, n in ((0, FANESIS), (FANESIS, KELOR), (KELOR, LUMROS), (LUMROS, NOIS))))
# Plays the first song of Junel Lobri from Albums, then holds Select on Wyngorbri Junan, two albums down; two turns
# after Menu move two rows (E).
ALBUM = (BOOT + OPEN + rows(ALBUMS) + OPEN + rows(JUNEL_LOBRI) + OPEN + OPEN + SETTLE + BACK + BACK
         + rows(WYNGORBRI_JUNAN - JUNEL_LOBRI) + "screenshot albums.png\n" + HOLD + PLAY_NEXT + OPEN
         + "screenshot album.png\n" + BACK + UP_NEXT + "screenshot up-next.png\n")
OTG = (BOOT + OPEN + rows(SONGS) + OPEN + rows(KELOR) + "screenshot idle-before.png\n" + HOLD
       + "screenshot idle-held.png\n" + rows(LEREN - KELOR) + OPEN + SETTLE + BACK + ONE_MORE + HOLD
       + ADD_TO_OTG + "screenshot closed.png\n" + ON_THE_GO + "screenshot otg.png\n")
# In Up Next: Options, Clear Up Next, and the question with Cancel highlighted; CLEAR moves to Clear and chooses it.
QUESTION = HOLD + OPEN
CLEAR = rows(1) + OPEN
CANCEL = (BOOT + PLAY_ELWYN + UP_NEXT + "screenshot up-next.png\n" + HOLD + "screenshot held.png\n" + BACK
          + "screenshot after-menu.png\n" + QUESTION + "screenshot question.png\n" + OPEN
          + "screenshot after-cancel.png\n" + BACK + OPEN + "screenshot reopened.png\n")
CLEARED = (PROBES + BOOT + PLAY_ELWYN + UP_NEXT + QUESTION + CLEAR + "screenshot cleared.png\n" + BACK + OPEN
           + "screenshot reopened.png\n" + NOW_PLAYING + "log cleared\n")
LAST_SONG = (PROBES + BOOT + OPEN + rows(SONGS) + OPEN + LAST + OPEN + SETTLE + BACK + NOW_PLAYING + "log cleared\n")
TO_SONG_END = f"wait {SECONDS}s\nscreenshot end.png\nlog end\n"
# From Songs: Music, Artists, and the one artist, Yarfapa Dunpa, below All. From an artist's row, its albums and All,
# its songs.
ARTIST_SONGS = OPEN + OPEN
ARTIST_NEXT = (BOOT + PLAY_ELWYN + LAST + "screenshot songs-end.png\n" + BACK + rows(ARTISTS - SONGS) + OPEN + rows(1)
               + "screenshot artists.png\n" + HOLD + "screenshot options.png\n" + BACK + "screenshot menu.png\n"
               + HOLD + PLAY_NEXT + "screenshot closed.png\n" + ARTIST_SONGS + "screenshot artist-songs.png\n" + BACK
               + BACK + UP_NEXT + "screenshot up-next.png\n" + LAST_40 + "screenshot up-next-end.png\n")
WITHOUT = (BOOT + PLAY_ELWYN + rows(KELOR) + "screenshot before.png\n" + HOLD + "screenshot held.png\n" + ON_THE_GO
           + "screenshot otg.png\n" + BACK + NOW_PLAYING + "screenshot np-after.png\n")

RUNS = {"queue": (QUEUE, "up-next", "area"), "references": (REFERENCES, "up-next", "area"),
        "song-end": (SONG_END, "up-next", "area"), "album": (ALBUM, "up-next", "area"),
        "otg": (OTG, "up-next", "area"), "cancel": (CANCEL, "up-next", "area"),
        "clear-end": (CLEARED + TO_SONG_END, "up-next", "area"),
        "list-end": (LAST_SONG + TO_SONG_END, "up-next", "area"),
        "artist-next": (ARTIST_NEXT, "up-next", "area"),
        "removed": (WITHOUT, "none", "area"), "stock": (WITHOUT, "none", "stock")}

# SHA-256 of the screens below the title bar, recorded from runs whose screenshots were checked by eye: Options with
# Play Next highlighted over Play Last and Add to On-The-Go; Up Next after the three adds, from Ñois Faor, and at its
# end, Lumros Mornes; On-The-Go with Kelor Elvelven and Lumros Mornes; Options from a hold in Up Next, with Clear Up
# Next; the question, Cancel highlighted over Clear; and a list with no rows.
OPTIONS_SCREEN = "246c817d3504953dc75ce962e8f79e0e60e26ead38064c9f96c3ac8f39ddaf87"
UP_NEXT_SCREEN = "06ca1c62e58c8c5b57afbca45df0447242e6cb50bde8ccfcd459c0ee978627c7"
UP_NEXT_END_SCREEN = "5a0b36af54f104a00ec6dd902f05425128a889b3d6a74a391f70fba5867f7f04"
OTG_SCREEN = "e0d5001cffdcb0540f1ab3b52463f09956a5f415304fe1d38acd91fbee2b8a20"
EDIT_OPTIONS_SCREEN = "f38c25d49a47724ce01e3d4efbc6167b90b88d79cd55de83f8229d1573a98fd2"
QUESTION_SCREEN = "4c17df9ae8cfd6fe2dd7d03317d39f4f949aef6d97ec241a396a5cdae7aae3ef"
EMPTY_LIST_SCREEN = "c89ffb053af02df055c75152c634d8a478a67386de1e88f222dbbeee33341685"


def list_row(png, n):
    pixels = png_pixels(png)
    top = ROW_TOP + ROW_HEIGHT * n
    return b"".join(bytes(pixels[y][x] for x in ROW_COLUMNS) for y in range(top, top + ROW_HEIGHT))


class UpNextOnThe3G(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for p in (STOCK, EMU, TESTLIB):
            if not p.exists():
                raise unittest.SkipTest(f"{p} is missing; see rainbos-3g's core/test_e2e.py")
        WORK.mkdir(parents=True, exist_ok=True)
        run(sys.executable, CORE / "build.py", "--stock", STOCK, "--out", WORK / "core")
        area = build_area(WORK / "core/rainbos-core.json", WORK / "area.bin")
        run(sys.executable, *BUILD_EXT, "--stock", STOCK, "--out", WORK, HERE)
        for disk, names in {"up-next": ("up-next",), "none": ()}.items():
            run(TESTLIB, "--tracks", TRACKS, "--audio", "--seconds", SECONDS,
                *(a for n in names for a in ("--add", f"RainbOS/ext/{n}.rbx={WORK / n}.rbx")),
                "--out", WORK / f"disk-{disk}.img")

        def start(name, script, disk, firmware):
            (WORK / f"{name}.txt").write_text(script)
            out = WORK / name
            shutil.rmtree(out, ignore_errors=True)
            out.mkdir()
            return subprocess.Popen(
                [str(EMU), "--model", "3g", "--firmware", str(area if firmware == "area" else STOCK),
                 "--disk", str(WORK / f"disk-{disk}.img"), "--quiet", "--power", "battery",
                 "--script", str(WORK / f"{name}.txt"), "--out", str(out)],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

        # UP_NEXT_ONLY=queue,otg runs only those; UP_NEXT_REUSE=1 checks the runs already in WORK.
        names = [n for n in RUNS if not os.environ.get("UP_NEXT_ONLY") or n in os.environ["UP_NEXT_ONLY"].split(",")]
        procs = {} if os.environ.get("UP_NEXT_REUSE") else {name: start(name, *RUNS[name]) for name in names}
        cls.logs = {}
        for name in names:
            output = procs[name].communicate()[0] if name in procs else ""
            log = WORK / name / "run.log"
            cls.logs[name] = output + (log.read_text() if log.exists() else "")

    def shot(self, name, shot):
        return (WORK / name / shot).read_bytes()

    def screen(self, name, shot, rows=BODY):
        return screen_rows(self.shot(name, shot), rows)

    def songs_started(self, name, after, before, at=PLAYING_STORE):
        """How many times the playing entry changed between two log lines of a run."""
        log = self.logs[name].split(f" s] {after}\n", 1)[1].split(f" s] {before}\n", 1)[0]
        return log.count(f"CPU at {at:#010x}")

    def assert_stopped(self, name, after="cleared"):
        """Between the log lines after and end, no song started and playback stopped."""
        self.assertEqual(self.songs_started(name, after, "end"), 0)
        self.assertEqual(self.songs_started(name, after, "end", PLAYING_CLEAR), 1)

    def assert_rows(self, name, a, b, n_rows=ROWS):
        for n in range(n_rows):
            with self.subTest(name=name, row=n):
                self.assertEqual(list_row(self.shot(name, a), n), list_row(self.shot(name, b), n))

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_holding_select_on_a_song_opens_options(self):
        self.assertEqual(self.screen("queue", "options.png"), OPTIONS_SCREEN)

    def test_play_next_and_play_last_play_in_that_order(self):
        # Ñois Faor, the last Play Next, then Kelor Elvelven, then the song after Elwyn in Songs.
        for i, ref in ((1, NOIS), (2, KELOR), (3, FANESIS)):
            with self.subTest(next=i):
                self.assertEqual(self.screen("queue", f"np-next{i}.png", NOW_PLAYING_TRACK),
                                 self.screen("references", f"ref{ref}.png", NOW_PLAYING_TRACK))
        self.assertEqual(self.songs_started("queue", "next", "end"), 3)

    def test_a_song_played_next_plays_when_the_song_before_it_ends(self):
        self.assertEqual(self.songs_started("song-end", "next", "end"), 1)
        self.assertEqual(self.screen("song-end", "np-end.png", NOW_PLAYING_TRACK),
                         self.screen("references", f"ref{KELOR}.png", NOW_PLAYING_TRACK))

    def test_the_playing_song_keeps_playing_while_songs_are_added(self):
        self.assertEqual(self.songs_started("queue", "adds", "next"), 0)
        self.assertEqual(self.screen("queue", "np-after.png", NOW_PLAYING_TRACK),
                         self.screen("queue", "np-start.png", NOW_PLAYING_TRACK))
        # "1 of 23" now, not "1 of 20".
        self.assertNotEqual(self.screen("queue", "np-after.png", NOW_PLAYING_POSITION),
                            self.screen("queue", "np-start.png", NOW_PLAYING_POSITION))

    def test_up_next_lists_the_songs_to_come_with_play_last_last(self):
        self.assertEqual(self.screen("queue", "up-next.png"), UP_NEXT_SCREEN)
        self.assertEqual(self.screen("queue", "up-next-end.png"), UP_NEXT_END_SCREEN)

    def test_play_next_on_an_album_puts_its_songs_next_in_order(self):
        # Wyngorbri Junan's three songs, then the rest of Junel Lobri.
        self.assert_rows("album", "up-next.png", "album.png", 3)

    def test_add_to_on_the_go_and_holding_with_nothing_playing_are_apples_add(self):
        self.assertEqual(self.screen("otg", "idle-held.png"), self.screen("otg", "idle-before.png"))
        # On-The-Go holds Kelor Elvelven, from the hold with nothing playing, and Lumros Mornes.
        self.assertEqual(self.screen("otg", "otg.png"), OTG_SCREEN)

    def test_holding_select_in_up_next_opens_options_with_clear_up_next(self):
        self.assertEqual(self.screen("cancel", "held.png"), EDIT_OPTIONS_SCREEN)
        self.assertEqual(self.screen("cancel", "question.png"), QUESTION_SCREEN)

    def test_cancel_and_menu_leave_the_queue_as_it_was(self):
        up_next = self.screen("cancel", "up-next.png")
        for shot in ("after-menu.png", "after-cancel.png", "reopened.png"):
            with self.subTest(shot):
                self.assertEqual(self.screen("cancel", shot), up_next)

    def test_clear_empties_up_next_and_playback_stops_at_the_end_of_the_song(self):
        for shot in ("cleared.png", "reopened.png"):
            with self.subTest(shot):
                self.assertEqual(self.screen("clear-end", shot), EMPTY_LIST_SCREEN)
        for name in ("clear-end", "list-end"):
            with self.subTest(name):
                self.assert_stopped(name)
        self.assertEqual(self.screen("clear-end", "end.png"), self.screen("list-end", "end.png"))

    def test_play_next_on_an_artist_puts_its_songs_next_in_order(self):
        self.assert_rows("artist-next", "up-next.png", "artist-songs.png")
        # The queue's own songs come after them, ending as Songs ends.
        self.assert_rows("artist-next", "up-next-end.png", "songs-end.png")

    def test_options_on_an_artist_goes_back_to_artists_on_its_row(self):
        self.assertEqual(self.screen("artist-next", "options.png"), OPTIONS_SCREEN)
        for shot in ("menu.png", "closed.png"):
            with self.subTest(shot):
                self.assertEqual(self.screen("artist-next", shot), self.screen("artist-next", "artists.png"))

    def test_with_the_extension_removed_the_player_is_stock(self):
        for shot in ("before.png", "held.png", "otg.png", "np-after.png"):
            with self.subTest(shot):
                self.assertEqual(self.screen("removed", shot), self.screen("stock", shot))
        self.assertEqual(self.screen("removed", "held.png"), self.screen("removed", "before.png"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
