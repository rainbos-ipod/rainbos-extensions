#!/usr/bin/env python3
"""End-to-end check of Up Next in rainbow-emu.

    python3 extensions/up-next/test_up_next.py

Builds the core, Up Next, Custom EQ and a firmware area with the core, and testlib disks of 20 silent songs of 70 s:
with Up Next, with Up Next and Custom EQ, and with no extension. Then it boots them in rainbow-emu at once, on
battery:

- queue: plays Elwyn from Songs, then holds Select on Kelor Elvelven and chooses Play Next, on Lumros Mornes and
  chooses Play Last, and on Ñois Faor and chooses Play Next. It opens Up Next, then Now Playing, and presses Next
  three times.
- references: plays Fanesis Morlo, Kelor Elvelven and Ñois Faor from Songs, for their Now Playing screens.
- song-end: plays Elwyn, chooses Play Next for Kelor Elvelven, and lets Elwyn play to its end.
- album: plays the first song of the album Junel Lobri from Albums, then holds Select on the next album, Müño Elsa,
  and chooses Play Next; opens the album and Up Next.
- otg: holds Select on Kelor Elvelven with nothing playing, then plays Léren, holds Select on Lumros Mornes and
  chooses Add to On-The-Go, and opens On-The-Go.
- shuffle: sets Shuffle to Songs, plays a song from Songs and holds Select on another.
- both: Custom EQ and Up Next: changes a band in Custom EQ's list, then plays Elwyn and chooses Play Next for Kelor
  Elvelven, and opens Up Next.
- hold-in-up-next: plays Elwyn, holds Select on Up Next's first row and opens On-The-Go.
- artist and artist-stock: plays a song from Artists, holds Select on the artist and opens On-The-Go, with Up Next
  and on Apple's firmware.
- long: a disk of 600 songs of 1 s. Plays the first song from Songs and pauses it, scrolls Songs and Up Next to
  their ends.
- removed and stock: the disk without the extension, on the core and on Apple's firmware: plays Elwyn, holds Select
  on Kelor Elvelven and opens On-The-Go.

Needs what core/test_e2e.py needs, found the same way by core/paths.py. Everything it writes goes under
build/up-next-test, or $UP_NEXT_WORK.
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
from paths import EMU, INSTALLER, REPO, STOCK, TESTLIB  # noqa: E402
from test_e2e import AREA_BYTES, png_pixels, run, screen_rows  # noqa: E402

WORK = Path(os.environ.get("UP_NEXT_WORK", REPO / "build/up-next-test"))
# rainbow-emu plays only what Apple's read-ahead cache holds, about 24.9 MB read when a song starts, and never
# refills it. 20 songs of 70 s at 128 kb/s, 22.4 MB, all fit, and the first song plays on through every add.
TRACKS = 20
SECONDS = 70
# More songs to come than the 500 rows Up Next once stopped at.
LONG_TRACKS = 600
SCREEN = range(128)
# Below the title bar, whose battery icon moves while it charges.
BODY = range(20, 128)
# Now Playing's title, artist and album lines.
NOW_PLAYING_TRACK = range(39, 87)
# Now Playing's "1 of 20".
NOW_PLAYING_POSITION = range(23, 33)
# Where the audio object stores a new playing entry at + 0x2a8, once each time another song starts. 0xa9424 and
# 0xa96b8 clear it just before.
PLAYING_STORE = 0xA9210

# Choose English and spend the wheel's first four positions, which move nothing; from then on every five positions
# move a list one row. The main menu has Music highlighted.
BOOT = "wait 10s\npress select\nwait 1s\nturn 4\nwait 300ms\n"
OPEN = "press select\nwait 2s\n"
BACK = "press menu\nwait 2s\n"
HOLD = "hold select 1500ms\nwait 1s\n"
# After a song starts, Apple reads ahead through the next songs' files before the interface takes input again.
SETTLE = "wait 10s\n"
# The wheel ignores its first four positions after boot, and again at some screen changes, which these spend. Where
# it does is from runs checked by eye: after Options closes, and after some returns from Now Playing.
DEAD = "turn 4\nwait 300ms\n"
# Options' rows. Each closes Options.
PLAY_NEXT = OPEN + DEAD
PLAY_LAST = "turn 5\nwait 300ms\n" + OPEN + DEAD
ADD_TO_OTG = "turn 10\nwait 300ms\n" + OPEN + DEAD
LAST = "turn 200\nwait 1s\n"


def down(rows):
    """Moves the highlight of a list or menu down. Each list keeps its highlight, and a list opened from its parent
    starts at its top. The scripts move only down, and up only to the top: in rainbow-emu a turn up after Now Playing
    can be lost."""
    return f"turn {5 * rows}\nwait 500ms\n" if rows else ""


TOP = "turn -100\nwait 1s\n"
# Songs, in Songs' order: Elwyn, Fanesis Morlo, Junfa, Kelor Elvelven, Léren, Lumros Mornes, Müorlo, Ñois Faor.
ELWYN, FANESIS, KELOR, LEREN, LUMROS, NOIS = 0, 1, 3, 4, 5, 7
# Rows of the main menu, Music, Settings and Albums.
SETTINGS = 2
SONGS, ALBUMS = 3, 2
SHUFFLE_ROW, CUSTOM_EQ = 2, 7
JUNEL_LOBRI, MUNO_ELSA = 1, 2
# From the main menu, with Music highlighted: Music, Songs, and Elwyn, which opens Now Playing; then back to Songs,
# with Elwyn highlighted.
PLAY_ELWYN = OPEN + down(SONGS) + OPEN + OPEN + "screenshot np-start.png\n" + SETTLE + BACK
# From a list in Music: Music, and its last item, Up Next.
UP_NEXT = BACK + LAST + OPEN
# From a list in Music: the main menu, and its last item, Now Playing.
NOW_PLAYING = BACK + BACK + LAST + OPEN
PROBES = f"probe-at {PLAYING_STORE:#x} heap\n"

QUEUE = (PROBES + BOOT + PLAY_ELWYN + "log adds\n"
         + down(KELOR) + HOLD + "screenshot options.png\n" + PLAY_NEXT + "screenshot closed.png\n"
         + down(LUMROS - KELOR) + HOLD + PLAY_LAST
         + down(NOIS - LUMROS) + HOLD + PLAY_NEXT
         + UP_NEXT + "screenshot up-next.png\n" + LAST + "screenshot up-next-end.png\n"
         + NOW_PLAYING + "screenshot np-after.png\nlog next\n"
         + "".join(f"press next\n{SETTLE}screenshot np-next{i}.png\n" for i in (1, 2, 3)) + "log end\n")
# Play Next on Kelor Elvelven, then Elwyn plays to its end.
SONG_END = (PROBES + BOOT + PLAY_ELWYN + down(KELOR) + HOLD + PLAY_NEXT + NOW_PLAYING + "log next\n"
            + f"wait {SECONDS}s\nscreenshot np-end.png\nlog end\n")
# Each song played from Songs, for its Now Playing screen.
REFERENCES = (BOOT + OPEN + down(SONGS) + OPEN
              + "".join(down(n - m) + OPEN + SETTLE + f"screenshot ref{n}.png\n" + BACK + DEAD
                        for m, n in ((0, FANESIS), (FANESIS, KELOR), (KELOR, NOIS))))
# Plays the first song of Junel Lobri, then holds Select on the next album, Müño Elsa.
ALBUM = (BOOT + OPEN + down(ALBUMS) + OPEN + down(JUNEL_LOBRI) + OPEN + OPEN + SETTLE + BACK + BACK + DEAD
         + down(MUNO_ELSA - JUNEL_LOBRI) + HOLD + PLAY_NEXT + "screenshot albums.png\n" + OPEN
         + "screenshot album.png\n" + BACK + UP_NEXT + "screenshot up-next.png\n")
# Holds Select on Kelor Elvelven with nothing playing, then plays Léren and adds Lumros Mornes to On-The-Go.
OTG = (BOOT + OPEN + down(SONGS) + OPEN + down(KELOR) + "screenshot idle-before.png\n" + HOLD
       + "screenshot idle-held.png\n" + down(LEREN - KELOR) + OPEN + SETTLE + BACK + DEAD + down(LUMROS - LEREN) + HOLD
       + ADD_TO_OTG + "screenshot closed.png\n" + BACK + TOP + OPEN + "screenshot playlists.png\n" + LAST + OPEN
       + "screenshot otg.png\n")
# Plays Elwyn, opens Up Next and holds Select on its first row, then opens On-The-Go.
HOLD_IN_UP_NEXT = (BOOT + PLAY_ELWYN + UP_NEXT + "screenshot up-next.png\n" + HOLD + "screenshot held.png\n" + BACK
                   + TOP + OPEN + LAST + OPEN + "screenshot otg.png\n")
# One Select on Shuffle sets it to Songs.
SHUFFLE = (BOOT + down(SETTINGS) + OPEN + down(SHUFFLE_ROW) + "press select\nwait 1s\nscreenshot shuffle-songs.png\n"
           + BACK + TOP + PLAY_ELWYN + down(KELOR) + "screenshot before.png\n" + HOLD + "screenshot held.png\n")
# Select on a band raises it by 3 dB. Then Music, and Play Next.
BOTH = (BOOT + down(SETTINGS) + OPEN + down(CUSTOM_EQ) + OPEN + "screenshot eq.png\npress select\nwait 1s\n"
        "screenshot eq-set.png\n" + BACK + BACK + TOP + PLAY_ELWYN + down(KELOR) + HOLD + "screenshot options.png\n"
        + PLAY_NEXT + UP_NEXT + "screenshot up-next.png\n")
# Plays the first song of the artist from Artists, then holds Select on the artist, and opens On-The-Go.
ARTIST = (BOOT + OPEN + down(1) + OPEN + down(1) + OPEN + OPEN + OPEN + SETTLE + BACK + BACK + BACK + HOLD
          + "screenshot held.png\n" + BACK + TOP + OPEN + LAST + OPEN + "screenshot otg.png\n")
# Plays the first song of 600 from Songs and pauses it, then the ends of Songs and of Up Next.
TO_END = "turn 3100\nwait 5s\n"
LONG = (BOOT + OPEN + down(SONGS) + OPEN + OPEN + "press play\n" + SETTLE + BACK + TO_END + "screenshot songs-end.png\n"
        + UP_NEXT + TO_END + "screenshot up-next-end.png\n")
WITHOUT = (BOOT + PLAY_ELWYN + down(KELOR) + "screenshot before.png\n" + HOLD + "screenshot held.png\n" + BACK + TOP
           + OPEN + LAST + OPEN + "screenshot otg.png\n" + BACK + NOW_PLAYING + "screenshot np-after.png\n")

# SHA-256 of the screens below the title bar, recorded from runs whose screenshots were checked by eye: Options with
# Play Next highlighted; Up Next after the three adds, from Ñois Faor, and at its end, Lumros Mornes; Up Next after
# Play Next on Müño Elsa, from Fanesis Morlo; On-The-Go with Kelor Elvelven and Lumros Mornes; Custom EQ's bands at
# 0 dB, and with 60 Hz at +3 dB; Up Next after Play Next on Kelor Elvelven with Custom EQ loaded; On-The-Go empty,
# with Apple's hint; and On-The-Go on Apple's firmware after a hold on Kelor Elvelven.
OPTIONS_SCREEN = "06eba5591f0c43c845930ceb9d31207185697218b38c591ae114d8626fb5b46d"
UP_NEXT_SCREEN = "0fed14a476fcca420bf8f06b89f5923bbd050e5cc9aaedf101d5809e986fe770"
UP_NEXT_END_SCREEN = "1ead2ee35073d5899aae6af2e8f92a2b71ebb786f08477361a35b0f170c3fc6b"
ALBUM_UP_NEXT_SCREEN = "b535fb4541306975fae551964792e4d8800097b295f7832c9800043f0e25266c"
OTG_SCREEN = "f58494dec4bf42424468e557fc8b98947de51f4953cd7eced5333ee6f0c2045e"
EQ_SCREEN = "848abf5db678c631a4ab9641f7e9aa8bcdcd1b052f8655cea368d118f464736b"
EQ_SET_SCREEN = "a95565ed8dba10c74a09e3d7c709a103fe3a2b92dd72151bfd634e93785275d9"
BOTH_UP_NEXT_SCREEN = "8c4cd9f021e914cc9bfbd69ad0e7e98227da4a164360ac88054be435e039f393"
EMPTY_OTG_SCREEN = "37dc856d53b8a31ecaa552cde2e18af0fcccb40d14f2c1c2c341d234cf1d9030"
STOCK_OTG_SCREEN = "115b309ce2388c3334219e10993cbd72463f0b9433b7c1bc2435e77765b80cdb"


def list_row(png, n, columns=range(0, 120)):
    """The pixels of row n of a list screen, six rows of 18 pixels under the title bar, left of arrows and scroll
    bar."""
    pixels = png_pixels(png)
    return b"".join(bytes(pixels[y][x] for x in columns) for y in range(20 + 18 * n, 38 + 18 * n))


class UpNextInEmulator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for p in (STOCK, EMU, INSTALLER, TESTLIB):
            if not p.exists():
                raise unittest.SkipTest(f"{p} is missing; see core/test_e2e.py")
        WORK.mkdir(parents=True, exist_ok=True)
        run(sys.executable, CORE / "build.py", "--stock", STOCK, "--out", WORK / "core")
        for ext in (HERE, HERE.parent / "custom-eq"):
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
        disks = {"up-next": ("up-next",), "both": ("up-next", "custom-eq"), "none": ()}
        for disk, names in disks.items():
            run(TESTLIB, "--tracks", TRACKS, "--audio", "--seconds", SECONDS,
                *(a for n in names for a in ("--add", f"RainbOS/ext/{n}.rbx={WORK / n}.rbx")),
                "--out", WORK / f"disk-{disk}.img")
        run(TESTLIB, "--tracks", LONG_TRACKS, "--audio", "--add", f"RainbOS/ext/up-next.rbx={WORK / 'up-next'}.rbx",
            "--out", WORK / "disk-long.img")

        def start(name, script, disk, firmware):
            (WORK / f"{name}.txt").write_text(script)
            out = WORK / name
            shutil.rmtree(out, ignore_errors=True)
            out.mkdir()
            return subprocess.Popen(
                [str(EMU), "--firmware", str(firmware), "--disk", str(WORK / f"disk-{disk}.img"), "--board",
                 "0x50013", "--quiet", "--power", "battery", "--script", str(WORK / f"{name}.txt"), "--out", str(out)],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

        runs = {"queue": (QUEUE, "up-next", area), "song-end": (SONG_END, "up-next", area),
                "references": (REFERENCES, "up-next", area), "album": (ALBUM, "up-next", area),
                "otg": (OTG, "up-next", area), "shuffle": (SHUFFLE, "up-next", area), "both": (BOTH, "both", area),
                "removed": (WITHOUT, "none", area), "stock": (WITHOUT, "none", STOCK),
                "hold-in-up-next": (HOLD_IN_UP_NEXT, "up-next", area), "artist": (ARTIST, "up-next", area), "artist-stock": (ARTIST, "none", STOCK),
                "long": (LONG, "long", area)}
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

    def songs_started(self, name, after, before):
        """How many times the playing entry changed between two log lines of a run."""
        log = self.logs[name].split(f" s] {after}\n", 1)[1].split(f" s] {before}\n", 1)[0]
        return log.count(f"CPU at {PLAYING_STORE:#010x}")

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

    def test_up_next_lists_every_song_to_come_past_500(self):
        # Songs' last rows are the queue's last songs, in play order.
        songs, up_next = self.shot("long", "songs-end.png"), self.shot("long", "up-next-end.png")
        for n in range(6):
            with self.subTest(row=n):
                self.assertEqual(list_row(up_next, n), list_row(songs, n))

    def test_play_next_on_an_album_puts_its_songs_next_in_order(self):
        album, up_next = self.shot("album", "album.png"), self.shot("album", "up-next.png")
        for n in range(6):
            with self.subTest(row=n):
                self.assertEqual(list_row(up_next, n), list_row(album, n))
        self.assertEqual(self.screen("album", "up-next.png"), ALBUM_UP_NEXT_SCREEN)

    def test_add_to_on_the_go_and_holding_with_nothing_playing_are_apples_add(self):
        self.assertEqual(self.screen("otg", "idle-held.png"), self.screen("otg", "idle-before.png"))
        self.assertEqual(self.screen("otg", "otg.png"), OTG_SCREEN)

    def test_while_shuffled_holding_select_stays_apples(self):
        self.assertEqual(self.screen("shuffle", "held.png"), self.screen("shuffle", "before.png"))

    def test_holding_select_in_up_next_does_nothing(self):
        self.assertEqual(self.screen("hold-in-up-next", "held.png"), self.screen("hold-in-up-next", "up-next.png"))
        self.assertEqual(self.screen("hold-in-up-next", "otg.png"), EMPTY_OTG_SCREEN)

    def test_holding_select_on_an_artist_stays_apples(self):
        for shot in ("held.png", "otg.png"):
            with self.subTest(shot):
                self.assertEqual(self.screen("artist", shot), self.screen("artist-stock", shot))

    def test_custom_eq_and_up_next_lists_work_together(self):
        self.assertEqual(self.screen("both", "eq.png"), EQ_SCREEN)
        self.assertEqual(self.screen("both", "eq-set.png"), EQ_SET_SCREEN)
        self.assertEqual(self.screen("both", "options.png"), OPTIONS_SCREEN)
        self.assertEqual(self.screen("both", "up-next.png"), BOTH_UP_NEXT_SCREEN)

    def test_with_the_extension_removed_the_player_is_stock(self):
        for shot in ("before.png", "held.png", "otg.png", "np-after.png"):
            with self.subTest(shot):
                self.assertEqual(self.screen("removed", shot), self.screen("stock", shot))
        self.assertEqual(self.screen("removed", "held.png"), self.screen("removed", "before.png"))
        self.assertEqual(self.screen("stock", "otg.png"), STOCK_OTG_SCREEN)


if __name__ == "__main__":
    unittest.main(verbosity=2)
