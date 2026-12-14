#!/usr/bin/env python3
"""End-to-end check of Up Next on the iPod Video in rainbow-emu (ticket 0260).

    RAINBOS_MODEL=ipod-video-5g python3 up-next/test_up_next_video.py
    RAINBOS_MODEL=ipod-video-5-5g python3 up-next/test_up_next_video.py

The Video's counterpart of test_up_next.py, for the model RAINBOS_MODEL names; it skips for any other. videotest.py
says what it needs. On testlib disks of 20 silent songs of 70 s, with Up Next and with no extension:

- queue: plays Elwyn from Songs, then holds Select on Kelor Elvelven and chooses Play Next, on Lumros Mornes and
  chooses Play Last, and on Ñois Faor and chooses Play Next. It opens Up Next, then Now Playing, and presses Next
  three times.
- references: plays Fanesis Morlo, Kelor Elvelven and Ñois Faor from Songs, for their Now Playing screens.
- song-end: plays Elwyn, chooses Play Next for Kelor Elvelven, and lets Elwyn play to its end.
- album: plays the first song of the album Junel Lobri from Albums, then holds Select on the next album, Müño Elsa,
  and chooses Play Next; opens the album and Up Next.
- clear: plays Elwyn, opens Up Next, holds Select there and clears it, opens Up Next again and Now Playing, and
  presses Next. list-end: plays the last song of Songs and presses Next, for what the player does at the end of a
  list.
- otg: holds Select on Kelor Elvelven with nothing playing, then plays Elwyn, holds Select on Lumros Mornes and
  chooses Add to On-The-Go, and opens On-The-Go. stock-otg: the same holds on Apple's firmware, with no Options.

Everything it writes goes under build/up-next-<model>.
"""

import hashlib
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from videotest import BOOT, MODEL, ROOT, TESTLIB, build, clean, emulate, png_pixels, run, skip_unless_video  # noqa: E402

WORK = ROOT / f"build/up-next-{MODEL}"
TRACKS = 20
SECONDS = 70
# Now Playing's title, artist and album lines, and its "1 of 20".
NOW_PLAYING_TRACK = range(70, 160)
NOW_PLAYING_POSITION = range(30, 60)
# Below the title bar, whose play icon and battery change.
BODY = range(24, 240)

OPEN = "press select\nwait 1500ms\n"
BACK = "press menu\nwait 2s\n"
HOLD = "hold select 1500ms\nwait 1s\n"
# After a song starts, Apple reads ahead through the next songs' files.
SETTLE = "wait 10s\n"
TOP = "turn -40\nwait 300ms\n"
LAST = "turn 100\nwait 1s\n"


def down(rows):
    """Moves the highlight of a list or menu down: four wheel positions a row."""
    return f"turn {4 * rows}\nwait 500ms\n" if rows else ""


# Options' rows. Each closes Options.
PLAY_NEXT = "press select\nwait 2s\n"
PLAY_LAST = down(1) + PLAY_NEXT
ADD_TO_OTG = down(2) + PLAY_NEXT
# Songs, in Songs' order: Elwyn, Fanesis Morlo, Junfa, Kelor Elvelven, Léren, Lumros Mornes, Müorlo, Ñois Faor.
ELWYN, FANESIS, KELOR, LUMROS, NOIS = 0, 1, 3, 5, 7
# Music's rows, without Album Artists: Playlists, Artists, Albums, Songs, and Up Next after Audiobooks, before the
# 5.5G's Search; and Albums' first two albums after All.
ALBUMS, SONGS, UP_NEXT_ROW = 2, 3, 8
JUNEL_LOBRI, MUNO_ELSA = 1, 2
# From the main menu after boot, with Music highlighted: Music, at its top.
MUSIC = OPEN + TOP
# Music, Songs, and Elwyn, which opens Now Playing; then back to Songs, with Elwyn highlighted.
PLAY_ELWYN = MUSIC + down(SONGS) + OPEN + OPEN + SETTLE + BACK
# From a list in Music: Music, and Up Next.
UP_NEXT = BACK + TOP + down(UP_NEXT_ROW) + OPEN
# From a list in Music: the main menu, and its last item, Now Playing.
NOW_PLAYING = BACK + BACK + LAST + OPEN + "wait 1s\n"
NEXT = "press next\n" + SETTLE

QUEUE = (BOOT + PLAY_ELWYN + down(KELOR) + HOLD + "screenshot options.png\n" + PLAY_NEXT
         + down(LUMROS - KELOR) + HOLD + PLAY_LAST + down(NOIS - LUMROS) + HOLD + PLAY_NEXT
         + UP_NEXT + "screenshot up-next.png\n" + LAST + "screenshot up-next-end.png\n"
         + NOW_PLAYING + "screenshot np-after.png\n"
         + "".join(f"{NEXT}screenshot np-next{i}.png\n" for i in (1, 2, 3)))
REFERENCES = (BOOT + MUSIC + down(SONGS) + OPEN
              + "".join(down(n - m) + OPEN + SETTLE + f"screenshot ref{n}.png\n" + BACK
                        for m, n in ((0, FANESIS), (FANESIS, KELOR), (KELOR, NOIS))))
# Play Next on Kelor Elvelven, then Elwyn plays to its end, about 80 s after boot.
SONG_END = BOOT + PLAY_ELWYN + down(KELOR) + HOLD + PLAY_NEXT + NOW_PLAYING + "wait 60s\nscreenshot np-end.png\n"
ALBUM = (BOOT + MUSIC + down(ALBUMS) + OPEN + down(JUNEL_LOBRI) + OPEN + OPEN + SETTLE + BACK + BACK
         + down(MUNO_ELSA - JUNEL_LOBRI) + HOLD + PLAY_NEXT + OPEN + "screenshot album.png\n" + BACK + UP_NEXT
         + "screenshot up-next.png\n")
# In Up Next: Options with Clear Up Next, and the question with Cancel highlighted; Clear, its second row.
CLEAR = (BOOT + PLAY_ELWYN + UP_NEXT + HOLD + "screenshot held.png\n" + OPEN + "screenshot question.png\n"
         + down(2) + OPEN + "screenshot cleared.png\n" + UP_NEXT + "screenshot reopened.png\n" + NOW_PLAYING
         + "screenshot np-cleared.png\npress next\nwait 5s\nscreenshot end.png\n")
LIST_END = (BOOT + MUSIC + down(SONGS) + OPEN + down(TRACKS - 1) + OPEN + SETTLE
            + "press next\nwait 5s\nscreenshot end.png\n")
# Kelor Elvelven held with nothing playing, then Lumros Mornes held while Elwyn plays; then Playlists' last row.
OTG_FIRST = BOOT + MUSIC + down(SONGS) + OPEN + down(KELOR) + HOLD + TOP + OPEN + SETTLE + BACK + down(LUMROS) + HOLD
OTG_AFTER = BACK + TOP + OPEN + LAST + OPEN + "screenshot otg.png\n"
OTG = OTG_FIRST + "screenshot options.png\n" + ADD_TO_OTG + OTG_AFTER
STOCK_OTG = OTG_FIRST + OTG_AFTER

# SHA-256 of the screens below the title bar, recorded from runs whose screenshots were checked by eye: Options with
# Play Next highlighted over Play Last and Add to On-The-Go; Up Next after the adds, reading Ñois Faor, Kelor
# Elvelven, Fanesis Morlo, Junfa, Kelor Elvelven, Léren, Lumros Mornes, Müorlo, Ñois Faor, and at its end Lumros
# Mornes; Up Next after Play Next on Müño Elsa, reading its songs from Fanesis Morlo, as the album does; Options from a
# hold in Up Next, with Clear Up Next; the question, Cancel highlighted over Clear; and Up Next with no rows.
OPTIONS_SCREEN = "7a4e707a9b64057069d66c5e875383fefda77796f370e2a3ac2b9c1080bb7d6a"
UP_NEXT_SCREEN = "e0bd3a8dc563cca2ad4d063ec3563e2ea4eb74f208959a8c4af4e796fbe833d3"
UP_NEXT_END_SCREEN = "c8e889efd592d2e953de33bb73f73595c9c498ea56c342a0ff5aa508577f4d4f"
ALBUM_UP_NEXT_SCREEN = "14f173cfaf9207bae2169adb7a9fbe335673fb973fd44f6782e16fb11ef8916a"
EDIT_OPTIONS_SCREEN = "d092040f85ff5d0e90c675fcf268fcf6cfa1239897f24790e26a7a6be620a6ed"
QUESTION_SCREEN = "0ccfaef8993493d63e8ed805059fde2ece363a0602bdb9ecd437b6fdef91c55a"
EMPTY_SCREEN = "9ada93b87344eaf1af250a6e0804e4fb162d9fd42bf35a403f7b4fa9e041fc09"


def rows_hash(png, rows):
    pixels, _ = png_pixels(png.read_bytes())
    return hashlib.sha256(b"".join(pixels[y] for y in rows)).hexdigest()


class UpNextOnTheVideo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        skip_unless_video()
        image = build(WORK, (HERE,))
        library = ("--tracks", TRACKS, "--audio", "--seconds", SECONDS)
        run(TESTLIB, *library, "--add", f"RainbOS/ext/up-next.rbx={WORK / 'up-next.rbx'}", "--out",
            WORK / "songs-up-next.img")
        run(TESTLIB, *library, "--out", WORK / "songs.img")
        ext = "songs-up-next.img"
        cls.logs, cls.loads = emulate(WORK, image, {
            "queue": (ext, QUEUE), "references": (ext, REFERENCES), "song-end": (ext, SONG_END),
            "album": (ext, ALBUM), "clear": (ext, CLEAR), "list-end": (ext, LIST_END), "otg": (ext, OTG),
            "stock-otg": ("songs.img", STOCK_OTG)})

    @classmethod
    def tearDownClass(cls):
        clean(WORK)

    def shot(self, name, shot, rows=BODY):
        return rows_hash(WORK / name / shot, rows)

    def track(self, name, shot):
        return self.shot(name, shot, NOW_PLAYING_TRACK)

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_the_extension_loads_and_adds_up_next_to_music(self):
        for name in ("queue", "clear", "otg"):
            with self.subTest(name):
                self.assertNotIn("refuse", self.loads[name])
                self.assertIn("up-next: Music ends with Up Next", self.loads[name])

    def test_holding_select_on_a_song_while_one_plays_opens_options(self):
        self.assertEqual(self.shot("queue", "options.png"), OPTIONS_SCREEN)
        self.assertEqual(self.shot("otg", "options.png"), OPTIONS_SCREEN)

    def test_up_next_lists_the_songs_to_come_in_order(self):
        self.assertEqual(self.shot("queue", "up-next.png"), UP_NEXT_SCREEN)
        self.assertEqual(self.shot("queue", "up-next-end.png"), UP_NEXT_END_SCREEN)

    def test_play_next_and_play_last_change_what_plays_next(self):
        for i, ref in ((1, NOIS), (2, KELOR), (3, FANESIS)):
            with self.subTest(next=i):
                self.assertEqual(self.track("queue", f"np-next{i}.png"), self.track("references", f"ref{ref}.png"))
        self.assertNotEqual(self.shot("queue", "np-after.png", NOW_PLAYING_POSITION),
                            self.shot("queue", "np-next1.png", NOW_PLAYING_POSITION))

    def test_a_song_added_with_play_next_plays_when_the_song_ends(self):
        self.assertEqual(self.track("song-end", "np-end.png"), self.track("references", f"ref{KELOR}.png"))

    def test_play_next_on_an_album_queues_its_songs_in_order(self):
        self.assertEqual(self.shot("album", "up-next.png"), ALBUM_UP_NEXT_SCREEN)

    def test_clear_up_next_empties_it_and_the_list_ends_after_the_playing_song(self):
        self.assertEqual(self.shot("clear", "held.png"), EDIT_OPTIONS_SCREEN)
        self.assertEqual(self.shot("clear", "question.png"), QUESTION_SCREEN)
        self.assertEqual(self.shot("clear", "cleared.png"), EMPTY_SCREEN)
        self.assertEqual(self.shot("clear", "reopened.png"), EMPTY_SCREEN)
        self.assertEqual(self.shot("clear", "end.png"), self.shot("list-end", "end.png"))

    def test_add_to_on_the_go_and_a_hold_with_nothing_playing_add_as_stock_does(self):
        self.assertEqual(self.shot("otg", "otg.png"), self.shot("stock-otg", "otg.png"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
