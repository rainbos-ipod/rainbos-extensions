#!/usr/bin/env python3
"""End-to-end check of the Album Art extension in rainbow-emu.

    python3 album-art/test_album_art.py

Builds the core and Album Art and a firmware area with the core, and a 100-track testlib library with `--covers`,
which embeds a generated front cover in the songs of every other album. It exports the library's volume to a
folder and runs `rainbow-installer covers` on it, as a person's installer run would on the mounted player. Then an
album arrives: the disks hold the same library with testlib's `--late-album`, two more songs at the end of the
Rainbow Test playlist that the installer never saw. It builds three disks of that library: one with the extension
and covers.bin, one with the extension and the same file rewritten as version 1, and one with covers.bin alone.
Four runs boot at once, each opening Music, Playlists, Rainbow Test and its first song, pausing it, and pressing
Next through all 27 songs with a screenshot of Now Playing at each:

- ext: the core with Album Art.
- v1: the core with Album Art and a version 1 covers.bin.
- control: the core without it.
- stock: Apple's firmware.

Which song plays at each screenshot comes from the disk's iTunesDB, which the test reads itself, and what it should
show from covers.bin, found by the key the installer documents: the album's picture, the stock screen for an album
the installer found no art for, or the placeholder the README draws for the late album. The playlist crosses all
three, so moving between songs changes the art and the layout. Free heap is read at every allocation and free while
Now Playing is on screen, and the core's report shows the read-ahead cache gave up a block for Album Art's (ticket
0205).

UpdateAlbumArtInEmulator checks Update Album Art, tickets 0089 and 0090, on the same library with the late album and
eleven late albums whose songs carry covers made by testlib: PNGs of every colour type at 8 and 16 bits with every
filter and every kind of deflate block, one wider than 768 pixels; a 300- and a 1,400-pixel baseline JPEG and a
500-pixel one in MP4 songs; and a progressive JPEG and an interlaced PNG, which it skips. Five runs: before, Late
Cover 1's song with the placeholder; update, Update Album Art from Settings with screenshots of its progress and
result, of the result after Select and a turn of the wheel, which leave it as it is (ticket 0111), then Late Cover 1's song with its new art, made from a PNG; nothing, the same on a disk with nothing to make;
stop, Menu while the 1,400-pixel cover decodes; again, the next boot of the update run's disk. Three more plug USB
in during a run (ticket 0126): while it looks, on a library of 10,000 songs, while it makes art, and while its last
slice writes covers.bin; each gets past disk mode's unmount, and after unplugging the last two run it again. It compares the new
pictures with what the installer makes of the same files, within a
tolerance, and prints the time per album. From the core's report it checks that the heap the extension holds and the
most it held change while the update runs, that it holds none after, and that the most shows a PNG's borrowed window
and row (ticket 0100).

AuditCasesInEmulator runs Update Album Art once on the audit's hard cases, tickets 0153 to 0157, each a late album
whose cover or songs pictures.py or testlib makes, with Hold Menu and a stale covers.new on the disk.
ManyNewAlbumsInEmulator, ticket 0204, runs it on 70 late albums, more than update.tmp's 64 pictures in 9 blocks.
IOpenPodLibraryInEmulator runs it on a library iOpenPod itself writes, when IOPENPOD_SRC and IOPENPOD_PYTHON name
its checkout and a Python with its dependencies. NoArtFolderInEmulator, ticket 0201, runs it with no RainbOS/art on
testlib's FAT32 disk and on the same files in an HFS+ volume behind an Apple partition map, made and read back with
macOS's hdiutil. test_native.py runs the same code natively under the sanitizers.

Needs what core/test_e2e.py needs, found the same way by core/paths.py, and a release build of rainbow-installer
with the covers command, from the installer's 0155 or later, which puts transparency on white as the player does.
Everything it writes goes under build/album-art.
"""

import os
import re
import shutil
import struct
import subprocess
import sys
import unittest
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from firmware import CORE, ROOT  # noqa: E402
from paths import EMU, INSTALLER, STOCK, TESTLIB  # noqa: E402
from test_e2e import AREA_BYTES, png_pixels, run, samples  # noqa: E402

WORK = ROOT / "build/album-art"
SONGS = 27
# The emulator's greys for the four shades, 0 white to 3 black.
GREYS = (255, 184, 104, 0)
# Where the picture goes, and the rows of the three lines beside it.
ART_X, ART_Y, SIDE = 4, 39, 48
LINES = range(39, 87)
# Rows outside the lines: the title bar, the position, the progress bar and the times.
OUTSIDE = [*range(0, 39), *range(87, 128)]
# The free heap Album Art must leave, as the findings of ticket 0050 set it.
MARGIN, FLOOR = 8 * 1024, 64 * 1024
APPLE_ALLOC, APPLE_FREE = 0xd97b8, 0xd9a50
# Where the audio object stores a new playing entry, once each time another song starts.
PLAYING_STORE = 0xA9210
# Disk mode: 0xd3c34 stops the music and calls 0xbb7fc, which has unmounted the data volume at 0xbb854.
DISK_MODE, UNMOUNTED = 0xD3C34, 0xBB854

OPEN = "press select\nwait 1s\n"
# Choose English, then Music, Playlists, Rainbow Test, and its first song; pause it at once, since each song lasts a
# second. Each Next waits for the song to change before its screenshot: at some timings, on Apple's firmware alone
# too, the player never opens the first song's decoder and then takes up to a second for each Next (ticket 0095).
SCRIPT = ("wait 12s\n" + OPEN * 4 + "press select\nwait 300ms\npress play\nwait 1s\n"
          + f"probe-at {APPLE_ALLOC:#x} heap\nprobe-at {APPLE_FREE:#x} heap\n"
          + "screenshot np-01.png\n"
          + "".join(f"press next\nrun-until {PLAYING_STORE:#x}\nwait 800ms\nscreenshot np-{i:02}.png\n"
                    for i in range(2, SONGS + 1)))


# ---- The library, read independently of the extension -------------------------------------------------------------

def u32(b, at):
    return struct.unpack_from("<I", b, at)[0]


def children(db, at, end):
    """The chunks from `at` to `end`: each a tag, header length at +4 and total length at +8, except the lists, mhlt,
    mhlp, mhla and mhli, which are headers only, their +8 a count, and whose children follow them. iOpenPod's
    databases hold the album list, mhla, and the artist list, mhli."""
    while at < end:
        tag, header = db[at:at + 4], u32(db, at + 4)
        total = header if tag in (b"mhlt", b"mhlp", b"mhla", b"mhli") else u32(db, at + 8)
        yield tag, at, header, total
        at += total


def string(db, at):
    n = u32(db, at + 0x1c)
    return db[at + 0x28:at + 0x28 + n].decode("utf-16-le")


def library(db):
    """The tracks by ID, each (album, artist), and the playlists by name, each a list of track IDs in order."""
    tracks, playlists = {}, {}
    for tag, at, header, total in children(db, u32(db, 4), len(db)):
        for t2, a2, h2, n2 in children(db, at + header, at + total):
            if t2 == b"mhit":
                strings = {u32(db, m + 12): string(db, m) for t3, m, _, _ in children(db, a2 + h2, a2 + n2)
                           if t3 == b"mhod" and u32(db, m + 12) in (3, 4)}
                tracks[u32(db, a2 + 16)] = (strings.get(3, ""), strings.get(4, ""))
            elif t2 == b"mhyp":
                name, ids = None, []
                for t3, m, _, _ in children(db, a2 + h2, a2 + n2):
                    if t3 == b"mhod" and u32(db, m + 12) == 1:
                        name = string(db, m)
                    elif t3 == b"mhip":
                        ids.append(u32(db, m + 0x18))
                playlists[name] = ids
    return tracks, playlists


def key(album, artist):
    """FNV-1a 64 over the album's UTF-16LE units, a zero unit and the artist's, each cut to 255 units."""
    h = 0xcbf29ce484222325
    for b in (album.encode("utf-16-le")[:510] + b"\0\0" + artist.encode("utf-16-le")[:510]):
        h = ((h ^ b) * 0x100000001b3) & 0xffffffffffffffff
    return h


NO_ART = 0xffffffff


def covers(data):
    """covers.bin's entries by key, each the picture as rows of greys, or None for an album without art."""
    assert data[:4] == b"RBA1"
    n, entries, pictures_at = u32(data, 12), u32(data, 16), u32(data, 24)
    out = {}
    for i in range(n):
        k, index = struct.unpack_from("<QI", data, entries + 12 * i)
        if index == NO_ART:
            out[k] = None
            continue
        px = data[pictures_at + 576 * index:pictures_at + 576 * (index + 1)]
        out[k] = [bytes(GREYS[(px[y * 12 + x // 4] >> (6 - 2 * (x % 4))) & 3] for x in range(SIDE))
                  for y in range(SIDE)]
    return out


def version_1(data):
    """The same covers.bin as version 1 wrote it: without its "no art" entries."""
    n, entries, pictures, pictures_at = u32(data, 12), u32(data, 16), u32(data, 20), u32(data, 24)
    kept = [data[entries + 12 * i:entries + 12 * (i + 1)] for i in range(n)]
    kept = [e for e in kept if u32(e, 8) != NO_ART]
    header = data[:4] + struct.pack("<4H5I", 1, 48, 12, 2, len(kept), 32, pictures, 32 + 12 * len(kept), 0)
    return header + b"".join(kept) + data[pictures_at:]


def placeholder():
    """The placeholder as the README draws it, as rows of greys: `.` white, `:` light grey, `x` dark grey, `#`
    black."""
    text = (HERE / "README.md").read_text()
    block = text.split("```text\n", 1)[1].split("```", 1)[0]
    rows = [bytes(GREYS[".:x#".index(c)] for c in line) for line in block.splitlines()]
    assert len(rows) == SIDE and all(len(r) == SIDE for r in rows)
    return rows


class AlbumArtInEmulator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for p in (STOCK, EMU, INSTALLER, TESTLIB):
            if not p.exists():
                raise unittest.SkipTest(f"{p} is missing; see core/test_e2e.py")
        WORK.mkdir(parents=True, exist_ok=True)
        run(sys.executable, CORE / "build.py", "--stock", STOCK, "--out", WORK / "core")
        run(sys.executable, CORE / "build_ext.py", "--stock", STOCK, "--out", WORK, HERE)

        stock_area = WORK / "stock-area.bin"
        stock_area.write_bytes(STOCK.read_bytes().ljust(AREA_BYTES, b"\0"))
        base = WORK / "base.bin"
        for p in (base, base.with_name(base.name + ".json")):
            p.unlink(missing_ok=True)
        run(INSTALLER, "backup", "--file", stock_area, "--out", base)
        area = WORK / "area.bin"
        run(INSTALLER, "build", "--stock", STOCK, "--base", base, "--patch", WORK / "core/rainbos-core.json",
            "--out", area)

        # The library, its volume as a mounted player shows it, and covers.bin written there by the installer.
        library_args = ("--tracks", 100, "--audio", "--covers")
        run(TESTLIB, *library_args, "--out", WORK / "library.img")
        volume = WORK / "volume"
        shutil.rmtree(volume, ignore_errors=True)
        run(TESTLIB, "export", WORK / "library.img", volume)
        cls.installer_said = run(INSTALLER, "covers", "--volume", volume)
        covers_bin = volume / "RainbOS/art/covers.bin"
        cls.covers = covers(covers_bin.read_bytes())
        covers_v1 = WORK / "covers-v1.bin"
        covers_v1.write_bytes(version_1(covers_bin.read_bytes()))

        # An album synced since the installer ran.
        late = (*library_args, "--late-album")
        art = ("--add", f"RainbOS/art/covers.bin={covers_bin}")
        ext = ("--add", f"RainbOS/ext/album-art.rbx={WORK / 'album-art.rbx'}")
        run(TESTLIB, *late, *art, *ext, "--out", WORK / "disk-ext.img", "--db", WORK / "iTunesDB")
        run(TESTLIB, *late, *ext, "--add", f"RainbOS/art/covers.bin={covers_v1}", "--out", WORK / "disk-v1.img")
        run(TESTLIB, *late, *art, "--out", WORK / "disk-control.img")
        cls.tracks, cls.playlists = library((WORK / "iTunesDB").read_bytes())

        def start(name, firmware, disk):
            (WORK / f"{name}.txt").write_text(SCRIPT)
            out = WORK / name
            shutil.rmtree(out, ignore_errors=True)
            out.mkdir()
            return subprocess.Popen(
                [str(EMU), "--firmware", str(firmware), "--disk", str(WORK / f"disk-{disk}.img"), "--board",
                 "0x50013", "--quiet", "--power", "battery", "--script", str(WORK / f"{name}.txt"), "--out", str(out),
                 "--save-disk", str(WORK / f"{name}.img")],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

        runs = {"ext": start("ext", area, "ext"), "v1": start("v1", area, "v1"),
                "control": start("control", area, "control"), "stock": start("stock", STOCK, "control")}
        cls.logs, cls.loads, cls.heaps = {}, {}, {}
        for name, p in runs.items():
            output = p.communicate()[0]
            log = WORK / name / "run.log"
            cls.logs[name] = output + (log.read_text() if log.exists() else "")
            for logs, path in ((cls.loads, "RainbOS/load.txt"), (cls.heaps, "RainbOS/heap.txt")):
                r = subprocess.run([str(TESTLIB), "cat", str(WORK / f"{name}.img"), path], capture_output=True,
                                   text=True)
                logs[name] = r.stdout if r.returncode == 0 else ""

    def screen(self, name, i):
        """The screen's 160 x 128 pixels; the screenshot also holds the edges of the controller's memory."""
        return [row[:160] for row in png_pixels((WORK / name / f"np-{i:02}.png").read_bytes())[:128]]

    def playing(self, i):
        """The album and artist of the playlist's i-th song, counting from 1."""
        return self.tracks[self.playlists["Rainbow Test"][i - 1]]

    def entry(self, i):
        """Whether covers.bin has an entry for the i-th song's album, and its picture, None if it has no art."""
        k = key(*self.playing(i))
        return k in self.covers, self.covers.get(k)

    def art(self, i):
        return self.entry(i)[1]

    def is_late(self, i):
        return not self.entry(i)[0]

    def area(self, shot):
        return [shot[ART_Y + y][ART_X:ART_X + SIDE] for y in range(SIDE)]

    def assert_beside(self, shot, i):
        """The lines moved right of the picture and are centred there, not where stock centres them."""
        self.assertTrue(all(v == 255 for y in LINES for v in shot[y][:ART_X] + shot[y][ART_X + SIDE:56]))
        self.assertNotEqual([shot[y][56:] for y in LINES], [self.screen("stock", i)[y][56:] for y in LINES])

    def lowest_heap(self, name):
        values = [int(v) for v in re.findall(r"probe heap 0x103ca088 = 0x[0-9a-f]+ \((\d+)\)", self.logs[name])]
        self.assertGreater(len(values), 100, f"{name} sampled the heap")
        return min(values)

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_the_installer_wrote_art_for_the_albums_with_covers_and_no_art_for_the_rest(self):
        self.assertIn("albums with art", self.installer_said)
        self.assertGreaterEqual(sum(p is not None for p in self.covers.values()), 4)
        self.assertGreaterEqual(sum(p is None for p in self.covers.values()), 4)

    def test_the_extension_loads_and_finds_covers_bin(self):
        self.assertIn("album-art: Now Playing shows art from covers.bin", self.loads["ext"])
        self.assertIn("album-art: Now Playing shows art from covers.bin", self.loads["v1"])
        self.assertNotIn("album-art", self.loads["control"])

    def test_the_playlist_crosses_albums_with_art_without_art_and_added_since(self):
        has = [self.art(i) is not None for i in range(1, SONGS + 1)]
        changes = [(a, b) for a, b in zip(has, has[1:]) if a != b]
        self.assertIn((True, False), changes)
        self.assertIn((False, True), changes)
        self.assertEqual([i for i in range(1, SONGS + 1) if self.is_late(i)], [SONGS - 1, SONGS])
        self.assertEqual(self.playing(SONGS), ("Late Arrivals", "Rainbow Test Late"))
        pictures = {tuple(self.art(i)) for i in range(1, SONGS + 1) if has[i - 1]}
        self.assertGreaterEqual(len(pictures), 2, "two albums with different art")

    def test_each_song_plays_the_same_in_every_run(self):
        for i in range(1, SONGS + 1):
            with self.subTest(song=i):
                outside = [self.screen("stock", i)[y] for y in OUTSIDE]
                for name in ("ext", "v1", "control"):
                    self.assertEqual([self.screen(name, i)[y] for y in OUTSIDE], outside, name)

    def test_a_song_from_an_album_with_art_shows_its_album_s_picture_beside_the_lines(self):
        for i in range(1, SONGS + 1):
            picture = self.art(i)
            if picture is None:
                continue
            with self.subTest(song=i, album=self.playing(i)[0]):
                for name in ("ext", "v1"):
                    shot = self.screen(name, i)
                    self.assertEqual(self.area(shot), picture, name)
                    self.assert_beside(shot, i)

    def test_a_song_whose_album_the_installer_found_no_art_for_shows_now_playing_as_on_stock(self):
        for i in range(1, SONGS + 1):
            if self.art(i) is None and not self.is_late(i):
                with self.subTest(song=i, album=self.playing(i)[0]):
                    self.assertEqual(self.screen("ext", i), self.screen("stock", i))

    def test_a_song_from_an_album_added_since_the_installer_ran_shows_the_placeholder_beside_the_lines(self):
        for i in (SONGS - 1, SONGS):
            with self.subTest(song=i):
                shot = self.screen("ext", i)
                self.assertEqual(self.area(shot), placeholder())
                self.assert_beside(shot, i)

    def test_with_a_version_1_file_every_album_without_a_picture_shows_now_playing_as_on_stock(self):
        for i in range(1, SONGS + 1):
            if self.art(i) is None:
                with self.subTest(song=i, album=self.playing(i)[0]):
                    self.assertEqual(self.screen("v1", i), self.screen("stock", i))

    def test_without_the_extension_now_playing_is_as_on_stock(self):
        for i in range(1, SONGS + 1):
            with self.subTest(song=i):
                self.assertEqual(self.screen("control", i), self.screen("stock", i))

    def cache_blocks(self, name):
        """The 256 KiB blocks Apple's music read-ahead cache took, from the core's report once it has filled."""
        got = [int(n) for n in re.findall(r"(?m)^event=tick .*\bcache_blocks=(\d+)", self.heaps[name])]
        self.assertTrue(got, f"{name} reports the cache")
        return got[-1]

    def test_free_heap_stays_within_the_margin(self):
        lowest, control = self.lowest_heap("ext"), self.lowest_heap("control")
        self.assertGreaterEqual(lowest, control - MARGIN)
        self.assertGreaterEqual(lowest, FLOOR)

    def test_album_art_s_block_comes_out_of_the_read_ahead_cache(self):
        # Ticket 0205: Album Art holds the rest of a cache block until the cache fills, so the cache gives up a block
        # whatever the library's size and the disk's format, and the heap left after it does not pay for the block.
        self.assertGreaterEqual(self.cache_blocks("control") - self.cache_blocks("ext"), 1)
        self.assertIn("album-art: gave back its share of a cache block", self.loads["ext"])


# ---- Update Album Art ---------------------------------------------------------------------------------------------

UPDATE = WORK / "update"
LATE_ARTIST = "Rainbow Test Late"
LATE_ALBUM = "Late Arrivals"
# The late albums with a cover, in the order testlib adds them and Rainbow Test opens with them: each a name, the
# testlib command and its options, and whether its songs are MP4s holding the picture in covr. The 300- and
# 1,400-pixel JPEGs are about the size of ticket 0050's photographs, 40 KB and 449 KB, by their grain. The PNGs
# cycle through the five filters row by row unless they name one.
COVERS = (("pga", "png", ("--side", "150", "--height", "200", "--colour", "grey-alpha", "--filter", "paeth"), False),
          ("c1400", "jpeg", ("--side", "1400", "--noise", "16", "--restart", "8"), False),
          ("c500", "jpeg", ("--side", "500", "--sampling", "444", "--noise", "16"), True),
          ("cprog", "jpeg", ("--side", "300", "--progressive"), False),
          ("c300", "jpeg", ("--side", "300", "--noise", "48"), False),
          ("p300", "png", ("--side", "300", "--noise", "48"), False),
          ("pgrey16", "png", ("--side", "200", "--colour", "grey", "--depth", "16", "--deflate", "fixed"), False),
          ("ppal", "png", ("--side", "120", "--colour", "palette", "--deflate", "stored"), False),
          ("prgba16", "png", ("--side", "256", "--colour", "rgba", "--depth", "16", "--noise", "8"), True),
          ("p780", "png", ("--side", "780", "--height", "820", "--colour", "grey"), False),
          ("pinter", "png", ("--side", "300", "--interlace"), False))
ART, SKIPPED_COVERS = (1, 2, 3, 5, 6, 7, 8, 9, 10), (4, 11)
# How close the player's picture must be to the installer's for the same file: they dither the same luminance at
# different scales, so they are compared as the means of 8 x 8 blocks of greys, 0 to 255.
BLOCK, MEAN_TOLERANCE, MAX_TOLERANCE = 8, 8, 24
# The screen's lines: 18 pixels each from y 20, the text left of the arrow a list row has.
LIST_ROW_TOP, LIST_ROW_HEIGHT, LIST_TEXT = 20, 18, range(0, 140)
# A list's highlight is a black bar the width of the screen; text never darkens this much of a line of pixels.
HIGHLIGHT_PIXELS = 120

# Music, Playlists, Rainbow Test and its first song, Late Cover 1's, paused at once.
PLAY_FIRST = "press select\nwait 1s\n" * 3 + "press select\nwait 300ms\npress play\nwait 1s\n"
# Choose English.
ENGLISH = "wait 12s\npress select\nwait 1s\n"
# From Now Playing back to the main menu, and from the main menu, its first row highlighted, to Settings and down to
# Update Album Art, after Contrast. The wheel's first turn after boot loses four positions.
TO_MENU = "press menu\nwait 1s\n" * 4
TO_ITEM = "turn 14\nwait 300ms\npress select\nwait 1s\nturn 39\nwait 500ms\nturn 8\nwait 500ms\nscreenshot item.png\n"
PROGRESS_SHOTS = 32
# Before: Late Cover 1's song plays with the placeholder. In the emulator, once a song of this library has played and
# paused, the extension's opens and reads failed for as long as was tried, -12 and -1, and the core's report stopped
# too; after the 1,400-pixel cover's song, with its 449 KB tag, even Now Playing's read of covers.bin failed. So the
# update runs boot straight to Settings, and only Late Cover 1's song plays after.
BEFORE_SCRIPT = ENGLISH + PLAY_FIRST + "screenshot before-1.png\n"
UPDATE_SCRIPT = (
    ENGLISH + "probe heap\n" + TO_ITEM + "press select\n"
    + "".join(f"wait 500ms\nscreenshot progress-{i:02}.png\n" for i in range(1, PROGRESS_SHOTS + 1))
    + "wait 4s\nscreenshot result.png\npress select\nwait 1s\nscreenshot result-select.png\nturn 3\nwait 500ms\n"
    + "screenshot result-turn.png\npress menu\nwait 1s\npress menu\nwait 1s\nprobe heap\n"
    + "turn -40\nwait 300ms\n" + PLAY_FIRST + "screenshot after-1.png\n"
    + "wait 10s\n")
# When Update Album Art is chosen and when its result shows, in ms after reset, from the waits before them.
UPDATE_CHOSEN_MS = sum(
    int(w[:-2]) if w.endswith("ms") else int(w[:-1]) * 1000
    for w in re.findall(r"wait (\w+)", UPDATE_SCRIPT[:UPDATE_SCRIPT.index("press select\nwait 500ms")]))
UPDATE_RESULT_MS = UPDATE_CHOSEN_MS + PROGRESS_SHOTS * 500
# A PNG borrows inflate's window, 32 KiB for every PNG here bigger than that, and a row; the widest row here is
# the 256-pixel RGBA cover's at 16 bits, 2,048 bytes.
PNG_WINDOW, WIDEST_ROW = 32768, 256 * 8
# Menu while the second cover, 1,400 pixels, decodes.
STOP_SCRIPT = (ENGLISH + TO_ITEM + "press select\nwait 700ms\npress menu\nwait 1s\n"
               + "screenshot stopped.png\nwait 10s\n")
# The next boot of the disk the update run saved: Update Album Art once more. Apple had not saved its Preferences, so
# the language is chosen again.
AGAIN_SCRIPT = ENGLISH + TO_ITEM + "press select\nwait 4s\nscreenshot again.png\nwait 10s\n"
# Ticket 0126: a computer takes the player over USB while Update Album Art runs. Disk mode unmounts the data volume
# about a second after the plug, in the interface task, between two of the run's slices. Looking takes one slice on
# this library, so that run uses a library of 10,000 songs without audio and no covers.bin, whose looking lasts
# 15.7 s on FAT32 and 11.7 s on HFS+ without USB (ticket 0206). 3,000 songs with audio took 3.6 s and 2.5 s, and with
# the cable in the run's slices come faster: on HFS+ looking ended 1.4 s after the plug, before disk mode began at
# 1.6 s, and the run stopped while making art. Making: the second cover, 1,400 pixels,
# decodes. Writing: the computer sets the configuration during the run's last slice, which writes covers.bin,
# measured with probes at the extension's code; the unmount waits for the slice. After unplugging, back to Settings
# and Update Album Art again: the wheel's first turn no longer loses positions. Each ends with 10 s for the core to
# write load.txt.
USB_PROBES = f"probe-at {UNMOUNTED:#x} heap\nprobe-at {DISK_MODE:#x} heap\n"
USB_OUT = "wait 6s\nusb unplug\nwait 5s\nscreenshot unplugged.png\n"
USB_AGAIN = ("turn -40\nwait 300ms\nturn 14\nwait 300ms\npress select\nwait 1s\nturn -80\nwait 500ms\nturn 49\n"
             "wait 500ms\nscreenshot item-again.png\npress select\nwait 24s\n")
USB_SCRIPTS = {
    "usb-looking": USB_PROBES + ENGLISH + TO_ITEM + "press select\nwait 1ms\nusb plug\n" + USB_OUT + "wait 10s\n",
    "usb-making": USB_PROBES + ENGLISH + TO_ITEM + "press select\nwait 2s\nusb plug\n" + USB_OUT + USB_AGAIN,
    "usb-writing": USB_PROBES + ENGLISH + TO_ITEM + "press select\nwait 9250ms\nusb plug\n" + USB_OUT + USB_AGAIN,
}


def blocks(rows):
    """The means of BLOCK x BLOCK blocks of a picture's greys."""
    k = BLOCK
    return [sum(rows[by * k + y][bx * k + x] for y in range(k) for x in range(k)) / (k * k)
            for by in range(SIDE // k) for bx in range(SIDE // k)]


def header_whole(data):
    """covers.bin's header agrees with its size, version 2, entries sorted with no repeats."""
    n, pictures, pictures_at = u32(data, 12), u32(data, 20), u32(data, 24)
    keys = [struct.unpack_from("<Q", data, 32 + 12 * i)[0] for i in range(n)]
    return (data[:4] == b"RBA1" and struct.unpack_from("<H", data, 4)[0] == 2 and pictures_at == 32 + 12 * n
            and len(data) == pictures_at + 576 * pictures and keys == sorted(set(keys)))


class UpdateAlbumArtInEmulator(unittest.TestCase):
    """Update Album Art makes the art for albums synced since the installer ran, on the player."""

    @classmethod
    def setUpClass(cls):
        for p in (STOCK, EMU, INSTALLER, TESTLIB):
            if not p.exists():
                raise unittest.SkipTest(f"{p} is missing; see core/test_e2e.py")
        UPDATE.mkdir(parents=True, exist_ok=True)
        run(sys.executable, CORE / "build.py", "--stock", STOCK, "--out", UPDATE / "core")
        run(sys.executable, CORE / "build_ext.py", "--stock", STOCK, "--out", UPDATE, HERE)
        stock_area = UPDATE / "stock-area.bin"
        stock_area.write_bytes(STOCK.read_bytes().ljust(AREA_BYTES, b"\0"))
        base = UPDATE / "base.bin"
        for p in (base, base.with_name(base.name + ".json")):
            p.unlink(missing_ok=True)
        run(INSTALLER, "backup", "--file", stock_area, "--out", base)
        area = UPDATE / "area.bin"
        run(INSTALLER, "build", "--stock", STOCK, "--base", base, "--patch", UPDATE / "core/rainbos-core.json",
            "--out", area)

        # The installer's covers.bin for the library before the late albums, and the late albums' covers.
        library_args = ("--tracks", 100, "--audio", "--covers")
        run(TESTLIB, *library_args, "--out", UPDATE / "library.img")
        volume = UPDATE / "volume"
        shutil.rmtree(volume, ignore_errors=True)
        run(TESTLIB, "export", UPDATE / "library.img", volume)
        run(INSTALLER, "covers", "--volume", volume)
        cls.covers_before = (volume / "RainbOS/art/covers.bin").read_bytes()
        late = list(library_args) + ["--late-album"]
        cls.cover_files = {}
        for name, kind, options, m4a in COVERS:
            path = UPDATE / f"{name}.{'jpg' if kind == 'jpeg' else 'png'}"
            run(TESTLIB, kind, *options, "--out", path)
            cls.cover_files[name] = path.read_bytes()
            late += ["--late-cover-m4a" if m4a else "--late-cover", path]
        ext = ("--add", f"RainbOS/ext/album-art.rbx={UPDATE / 'album-art.rbx'}")
        run(TESTLIB, *late, *ext, "--add", f"RainbOS/art/covers.bin={volume / 'RainbOS/art/covers.bin'}",
            "--out", UPDATE / "disk-late.img", "--db", UPDATE / "iTunesDB")
        cls.tracks, cls.playlists = library((UPDATE / "iTunesDB").read_bytes())

        # What the installer makes of the same library, late albums and all: the pictures to compare with, and a
        # covers.bin with nothing left to make.
        late_volume = UPDATE / "late-volume"
        shutil.rmtree(late_volume, ignore_errors=True)
        run(TESTLIB, *late, "--out", UPDATE / "late-library.img")
        run(TESTLIB, "export", UPDATE / "late-library.img", late_volume)
        run(INSTALLER, "covers", "--volume", late_volume)
        installer_bin = late_volume / "RainbOS/art/covers.bin"
        cls.installer_bin = installer_bin.read_bytes()
        cls.installer = covers(cls.installer_bin)
        run(TESTLIB, *late, *ext, "--add", f"RainbOS/art/covers.bin={installer_bin}", "--out",
            UPDATE / "disk-nothing.img")
        # 10,000 songs and RainbOS/art with no covers.bin, so that looking lasts past disk mode's unmount.
        (UPDATE / "art-folder.txt").write_text("RainbOS/art, without covers.bin\n")
        run(TESTLIB, "--tracks", 10000, *ext, "--add",
            f"RainbOS/art/folder.txt={UPDATE / 'art-folder.txt'}", "--out", UPDATE / "disk-big.img")

        def start(name, disk, script):
            (UPDATE / f"{name}.txt").write_text(script)
            out = UPDATE / name
            shutil.rmtree(out, ignore_errors=True)
            out.mkdir()
            return subprocess.Popen(
                [str(EMU), "--firmware", str(area), "--disk", str(disk), "--board", "0x50013", "--quiet", "--power",
                 "battery", "--script", str(UPDATE / f"{name}.txt"), "--out", str(out), "--save-disk",
                 str(UPDATE / f"{name}.img")],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

        cls.logs, cls.loads, cls.heaps = {}, {}, {}

        def finish(runs):
            for name, p in runs.items():
                output = p.communicate()[0]
                log = UPDATE / name / "run.log"
                cls.logs[name] = output + (log.read_text() if log.exists() else "")
                cls.loads[name] = cls.cat(name, "RainbOS/load.txt").decode(errors="replace")
                cls.heaps[name] = cls.cat(name, "RainbOS/heap.txt").decode(errors="replace")

        finish({"before": start("before", UPDATE / "disk-late.img", BEFORE_SCRIPT),
                "update": start("update", UPDATE / "disk-late.img", UPDATE_SCRIPT),
                "nothing": start("nothing", UPDATE / "disk-nothing.img", UPDATE_SCRIPT),
                "stop": start("stop", UPDATE / "disk-late.img", STOP_SCRIPT)})
        shutil.copy(UPDATE / "update.img", UPDATE / "disk-again.img")
        finish({"again": start("again", UPDATE / "disk-again.img", AGAIN_SCRIPT),
                **{name: start(name, UPDATE / ("disk-big.img" if name == "usb-looking" else "disk-late.img"), script)
                   for name, script in USB_SCRIPTS.items()}})

    @classmethod
    def cat(cls, name, path):
        r = subprocess.run([str(TESTLIB), "cat", str(UPDATE / f"{name}.img"), path], capture_output=True)
        return r.stdout if r.returncode == 0 else b""

    def shot(self, name, png):
        return [row[:160] for row in png_pixels((UPDATE / name / png).read_bytes())[:128]]

    def list_row(self, shot, r):
        top = LIST_ROW_TOP + r * LIST_ROW_HEIGHT
        return [bytes(shot[y][x] for x in LIST_TEXT) for y in range(top, top + LIST_ROW_HEIGHT)]

    def late_key(self, n):
        return key(f"Late Cover {n}", LATE_ARTIST)

    def after(self, name="update"):
        return self.cat(name, "RainbOS/art/covers.bin")

    def test_every_run_finishes_its_script(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_rainbow_test_opens_with_the_late_covers(self):
        ids = self.playlists["Rainbow Test"]
        self.assertEqual(self.tracks[ids[0]], ("Late Cover 1", LATE_ARTIST))
        self.assertEqual(self.tracks[ids[2]], ("Late Cover 2", LATE_ARTIST))

    def test_an_album_added_since_shows_the_placeholder_then_its_art_after_update_album_art(self):
        art = covers(self.after())
        rows = lambda shot: [shot[ART_Y + y][ART_X:ART_X + SIDE] for y in range(SIDE)]  # noqa: E731
        self.assertEqual(rows(self.shot("before", "before-1.png")), placeholder())
        # Late Cover 1's cover is a PNG.
        self.assertEqual(self.cover_files[COVERS[0][0]][:4], b"\x89PNG")
        self.assertIsNotNone(art[self.late_key(1)])
        self.assertEqual(rows(self.shot("update", "after-1.png")), art[self.late_key(1)])

    def test_the_player_s_picture_matches_the_installer_s_for_the_same_file_within_the_tolerance(self):
        art = covers(self.after())
        for n in ART:
            with self.subTest(album=n):
                ours, theirs = blocks(art[self.late_key(n)]), blocks(self.installer[self.late_key(n)])
                diffs = [abs(a - b) for a, b in zip(ours, theirs)]
                print(f"Late Cover {n}: 8 x 8 block means differ by {sum(diffs) / len(diffs):.1f} on average, "
                      f"{max(diffs):.1f} at most")
                self.assertLessEqual(sum(diffs) / len(diffs), MEAN_TOLERANCE)
                self.assertLessEqual(max(diffs), MAX_TOLERANCE)

    def test_covers_bin_keeps_every_old_entry_and_adds_the_new_albums_in_one_whole_file(self):
        data = self.after()
        self.assertTrue(header_whole(data))
        old, new = covers(self.covers_before), covers(data)
        for k, picture in old.items():
            self.assertEqual(new[k], picture)
        self.assertIsNone(new[key(LATE_ALBUM, LATE_ARTIST)], "no art")
        for n in ART:
            self.assertIsNotNone(new[self.late_key(n)])
        for n in SKIPPED_COVERS:
            self.assertNotIn(self.late_key(n), new, "skipped, with no entry")
        self.assertEqual(len(new), len(old) + 10)
        self.assertEqual(self.cat("update", "RainbOS/art/covers.new"), b"")
        self.assertEqual(self.cat("update", "RainbOS/art/update.tmp"), b"")

    def test_the_log_counts_each_album_and_says_why_it_skipped_two(self):
        load = self.loads["update"]
        self.assertIn(f"album-art: {LATE_ALBUM}: no picture", load)
        self.assertIn("album-art: Late Cover 4: skipped, a progressive JPEG", load)
        self.assertIn("album-art: Late Cover 11: skipped, an interlaced PNG", load)
        self.assertIn("album-art: Late Cover 3: 500 x 500 JPEG at 1/8", load)
        self.assertIn("album-art: Update Album Art: 9 added, 1 without art, 2 skipped, of 12 new albums;", load)

    def test_png_covers_of_every_colour_type_depth_filter_and_block_kind_make_art(self):
        load = self.loads["update"]
        for n, size, scale in ((1, "150 x 200", 1), (6, "300 x 300", 1), (7, "200 x 200", 1), (8, "120 x 120", 1),
                               (9, "256 x 256", 1), (10, "780 x 820", 2)):
            m = re.search(rf"Late Cover {n}: {size} PNG at 1/{scale} in (\d+) ms of work, (\d+) ms in all", load)
            self.assertIsNotNone(m, f"Late Cover {n}")
            print(f"PNG {size}: {m[1]} ms of work, {m[2]} ms from start to end in the emulator")

    def test_time_per_album_for_300_and_1400_pixel_covers_is_measured(self):
        load = self.loads["update"]
        for n, side, scale in ((5, 300, 4), (2, 1400, 8)):
            m = re.search(rf"Late Cover {n}: {side} x {side} JPEG at 1/{scale} in (\d+) ms of work, (\d+) ms in all",
                          load)
            self.assertIsNotNone(m, f"Late Cover {n}")
            print(f"{side} x {side}: {m[1]} ms of work, {m[2]} ms from start to end in the emulator")

    def test_progress_shows_and_moves_on_then_the_result_stays(self):
        settings = self.shot("update", "item.png")
        result = self.shot("update", "result.png")
        nothing = self.shot("nothing", "result.png")
        # The list replaces Settings while the first albums are made; Settings' rows are other text.
        progress = [s for s in (self.shot("update", f"progress-{i:02}.png") for i in range(1, PROGRESS_SHOTS + 1))
                    if self.list_row(s, 2) != self.list_row(settings, 2)]
        self.assertGreaterEqual(len(progress), PROGRESS_SHOTS // 2)
        # The status row moves on, album n of 6, then shows the end, which stays.
        statuses = [tuple(self.list_row(s, 0)) for s in progress]
        running = {st for st in statuses if st != tuple(self.list_row(result, 0))}
        self.assertGreaterEqual(len(running), 2, "at least two albums' progress")
        self.assertEqual(progress[-1], result)
        self.assertNotEqual(result, nothing)

    def shows(self, name):
        """The sentences the run's screen showed at the end, as the extension logs them."""
        m = re.findall(r"(?m)^album-art: the screen says: (.*)$", self.loads[name])
        self.assertTrue(m, name)
        return m[-1]

    def test_the_result_says_in_sentences_what_was_added_what_has_no_art_and_what_could_not_be_read(self):
        self.assertEqual(self.shows("update"),
                         "12 new albums. Added art for 9. 1 has no art. Could not read 2, which the installer on a Mac reads.")
        self.assertEqual(self.shows("again"), "2 new albums. Could not read 2, which the installer on a Mac reads.")

    def at(self, name, address):
        """The virtual times, in s, at which the run reached an address it probes."""
        return [float(m) for m in re.findall(rf"(?m)^\[ *\d+ steps +([\d.]+) s\] CPU at {address:#010x}:",
                                             self.logs[name])]

    def test_usb_during_update_album_art_gets_past_the_unmount(self):
        for name in USB_SCRIPTS:
            with self.subTest(name):
                self.assertEqual(len(self.at(name, UNMOUNTED)), 1)

    def test_usb_while_looking_or_making_stops_the_run_and_keeps_nothing(self):
        for name, phase, albums in (("usb-looking", "looking", 128), ("usb-making", "making art", 12)):
            with self.subTest(name):
                self.assertIn(f"album-art: Update Album Art stopped for a USB connection while {phase}; kept none "
                              f"of its {albums} albums", self.loads[name])
        # The 10,000-song library had no covers.bin, and the stopped run made none.
        self.assertEqual(self.cat("usb-looking", "RainbOS/art/covers.bin"), b"")
        self.assertEqual(self.cat("usb-looking", "RainbOS/art/covers.new"), b"")
        self.assertEqual(self.cat("usb-making", "RainbOS/art/covers.new"), b"")
        self.assertEqual(self.cat("usb-making", "RainbOS/art/update.tmp"), b"")

    def test_after_usb_mid_run_the_next_run_makes_the_albums_the_stopped_one_did_not(self):
        self.assertEqual(self.shows("usb-making"),
                         "12 new albums. Added art for 9. 1 has no art. Could not read 2, which the installer on a Mac reads.")
        self.assertTrue(header_whole(self.after("usb-making")))
        self.assertEqual(self.after("usb-making"), self.after())

    def test_usb_while_writing_lets_the_write_finish_first(self):
        load = self.loads["usb-writing"]
        self.assertNotIn("stopped for a USB connection", load)
        # The computer set the configuration before disk mode began, while the last slice wrote covers.bin.
        configured = float(re.search(r"(?m)^\[ *\d+ steps +([\d.]+) s\] usb: enumerated", self.logs["usb-writing"])[1])
        self.assertLess(configured, self.at("usb-writing", DISK_MODE)[0])
        self.assertIn("album-art: Update Album Art: 9 added, 1 without art, 2 skipped, of 12 new albums;", load)
        self.assertEqual(self.after("usb-writing"), self.after())
        # Run again after unplugging, it finds only the two it could not read, as the next boot's run does.
        self.assertEqual(self.shows("usb-writing"), "2 new albums. Could not read 2, which the installer on a Mac reads.")

    def test_with_every_album_checked_the_result_says_so_and_counts_the_art(self):
        # Albums, not pictures: the installer stores a picture several albums share once (ticket 0156).
        entries = covers(self.installer_bin)
        art = sum(p is not None for p in entries.values())
        self.assertTrue(art and len(entries) - art)
        self.assertEqual(self.shows("nothing"),
                         f"Every album is already checked. {art} have art. {len(entries) - art} have none.")

    def test_no_line_of_the_result_is_highlighted_or_moves_with_select_or_the_wheel(self):
        for name in ("update", "nothing"):
            with self.subTest(run=name):
                result = self.shot(name, "result.png")
                for y in range(LIST_ROW_TOP, len(result)):
                    self.assertLess(sum(1 for g in result[y] if g < 128), HIGHLIGHT_PIXELS, f"a bar at y {y}")
                self.assertTrue(any(g < 128 for row in result[LIST_ROW_TOP:] for g in row), "text shows")
                self.assertEqual(self.shot(name, "result-select.png"), result, "Select")
                self.assertEqual(self.shot(name, "result-turn.png"), result, "the wheel")

    def test_menu_stops_the_run_and_keeps_the_finished_albums(self):
        load = self.loads["stop"]
        self.assertIn("album-art: Update Album Art: 1 added, 1 without art, 0 skipped, of 12 new albums;", load)
        data = self.after("stop")
        self.assertTrue(header_whole(data))
        new = covers(data)
        self.assertIsNone(new[key(LATE_ALBUM, LATE_ARTIST)])
        self.assertIsNotNone(new[self.late_key(1)])
        for n in range(2, len(COVERS) + 1):
            self.assertNotIn(self.late_key(n), new)
        self.assertEqual(self.shot("stop", "stopped.png"), self.shot("stop", "item.png"), "back on Settings")

    def test_an_album_scanned_without_art_is_not_scanned_again(self):
        load = self.loads["again"]
        self.assertNotIn(LATE_ALBUM, load)
        self.assertIn("album-art: Update Album Art: 0 added, 0 without art, 2 skipped, of 2 new albums;", load)
        self.assertNotEqual(self.shot("again", "again.png"), self.shot("nothing", "result.png"))

    def test_with_nothing_new_the_run_writes_nothing(self):
        self.assertIn("album-art: Update Album Art: 0 added, 0 without art, 0 skipped, of 0 new albums;",
                      self.loads["nothing"])
        self.assertEqual(self.cat("nothing", "RainbOS/art/covers.new"), b"")

    def test_the_report_s_heap_for_the_extension_changes_while_the_run_borrows_and_returns_after(self):
        def heap(x):
            now, most = x["ext.album-art"].split("/")
            return int(now), int(most)
        report = self.heaps["update"]
        self.assertRegex(report, r"(?im)^ext album-art\.rbx: id=album-art image=\d+ bss=\d+ trampolines=\d+ block=\d+ ")
        s = [x for x in samples(report) if "ext.album-art" in x]
        before = [x for x in s if int(x["ms"]) < UPDATE_CHOSEN_MS]
        during = [x for x in s if UPDATE_CHOSEN_MS < int(x["ms"]) < UPDATE_RESULT_MS]
        after = [x for x in s if int(x["ms"]) > UPDATE_RESULT_MS]
        self.assertTrue(before and during and after, report)
        print("album-art heap now/most: " + ", ".join(f"{x['ms']} ms {x['ext.album-art']}" for x in s))
        for x in before:
            self.assertEqual(heap(x), (0, 0))
        self.assertTrue(any(heap(x) != (0, 0) for x in during), "the figures change while the run borrows")
        now, most = heap(after[-1])
        self.assertEqual(now, 0, "every borrowed block is given back")
        self.assertEqual(most, max(heap(x)[1] for x in s))
        self.assertGreaterEqual(most, PNG_WINDOW + WIDEST_ROW, "the most held is a PNG's window and row")
        self.assertLess(most, 2 * PNG_WINDOW, "one PNG at a time")

    def test_free_heap_at_the_menus_is_unchanged_by_the_run(self):
        def menus(name):
            values = [int(v) for v in re.findall(r"probe heap 0x103ca088 = 0x[0-9a-f]+ \((\d+)\)", self.logs[name])]
            self.assertEqual(len(values), 2, name)
            return values
        update, nothing = menus("update"), menus("nothing")
        print(f"free heap at the main menu before and after: {update} with the work, {nothing} with none")
        # A PNG borrows its window and row from Apple's heap, more than 256 bytes, and gives them back. Apple's own
        # allocations for the songs the run opens move the total by up to about 100 bytes: 68 with the PNG memory
        # made static for a trial, so the heap untouched by it. A borrowed block the run kept would move it by more.
        self.assertLess(abs((update[1] - update[0]) - (nothing[1] - nothing[0])), 256)


# ---- The audit's cases, tickets 0153 to 0157 -------------------------------------------------------------------------

def firmware_area(work):
    """Builds the core, Album Art and Hold Menu into `work`, and the firmware area with the core."""
    run(sys.executable, CORE / "build.py", "--stock", STOCK, "--out", work / "core")
    for extension in (HERE, HERE.parent / "hold-menu"):
        run(sys.executable, CORE / "build_ext.py", "--stock", STOCK, "--out", work, extension)
    stock_area = work / "stock-area.bin"
    stock_area.write_bytes(STOCK.read_bytes().ljust(AREA_BYTES, b"\0"))
    base = work / "base.bin"
    for p in (base, base.with_name(base.name + ".json")):
        p.unlink(missing_ok=True)
    run(INSTALLER, "backup", "--file", stock_area, "--out", base)
    area = work / "area.bin"
    run(INSTALLER, "build", "--stock", STOCK, "--base", base, "--patch", work / "core/rainbos-core.json", "--out",
        area)
    return area


def library_of(path):
    return library(Path(path).read_bytes())

sys.path.insert(0, str(HERE))
import pictures as P  # noqa: E402

CASES_WORK = WORK / "cases"


def picture_shades(data):
    """covers.bin's entries by key, each its 576-byte picture, or None for an album without art."""
    n, entries, pictures_at = u32(data, 12), u32(data, 16), u32(data, 24)
    out = {}
    for i in range(n):
        k, index = struct.unpack_from("<QI", data, entries + 12 * i)
        out[k] = None if index == NO_ART else data[pictures_at + 576 * index:pictures_at + 576 * (index + 1)]
    return out


def tracks_of(db):
    """Each song's mhit: its offset, album and the offset and text of its path string."""
    for tag, at, header, total in children(db, u32(db, 4), len(db)):
        for t2, a2, h2, n2 in children(db, at + header, at + total):
            if t2 != b"mhit":
                continue
            strings = {u32(db, m + 12): (m, string(db, m)) for t3, m, _, _ in children(db, a2 + h2, a2 + n2)
                       if t3 == b"mhod" and u32(db, m + 12) in (2, 3, 4)}
            if 2 in strings and 3 in strings:
                yield a2, strings[3][1], strings[2]


def retarget(db, album):
    """Points the album's songs, in order, at other files beside theirs: the path's file name starts with a letter
    from "XYZW" in place of its T, so the database keeps its size. Returns the database and the volume paths."""
    db, paths = bytearray(db), []
    for _, name, (m, path) in tracks_of(bytes(db)):
        if name != album:
            continue
        at = m + 0x28 + 2 * (path.rindex(":") + 1)
        assert db[at:at + 2] == "T".encode("utf-16-le"), path
        letter = "XYZW"[len(paths)]
        db[at:at + 2] = letter.encode("utf-16-le")
        parts = path.lstrip(":").split(":")
        parts[-1] = letter + parts[-1][1:]
        paths.append("/".join(parts))
    return bytes(db), paths


class Songs:
    """A case whose album's songs are these files, in order, rather than testlib's songs with a cover; with joins,
    its songs take that case's album's name and so join it, after its own songs; with thumbnails, a picture or None
    for each song, which an ArtworkDB laid out as iOpenPod writes it holds for the song, linked by its database ID."""

    def __init__(self, *files, joins=None, thumbnails=None):
        self.files, self.joins, self.thumbnails = files, joins, thumbnails


def band(n, side=320):
    """A thumbnail whose album is told by the height of its black band: band n + 1 of 6."""
    return [[0 if y < side * (n + 1) // 6 else 255 for x in range(side)] for y in range(side)]


def rename_album(db, old, new):
    """Gives the album's songs another album name of the same length."""
    assert len(old) == len(new)
    db = bytearray(db)
    for a, name, _ in tracks_of(bytes(db)):
        if name == old:
            for t3, m, _, _ in children(db, a + u32(db, a + 4), a + u32(db, a + 8)):
                if t3 == b"mhod" and u32(db, m + 12) == 3:
                    db[m + 0x28:m + 0x28 + 2 * len(old)] = new.encode("utf-16-le")
    return bytes(db)


# The cases: each a late album's cover file, made here by pictures.py or by testlib, in the order Update Album Art
# makes them. Fourteen 1,400-pixel JPEGs come first, about 1.5 s each, so the run lasts long enough to leave it and
# choose it again.
RED_1 = [[(200, 30, 30)]]
SLOW = ("--side", "1400", "--noise", "16", "--restart", "8")
GRADIENT = P.gradient(96, 96)
HALF_CLEAR = [[(30, 30, 30, 0 if x < 48 else 255) for x in range(96)] for y in range(96)]
# White at 1,600 pixels, decoded at 1/4; the native test decodes 3,200 at 1/8, about 20 s of work here.
WHITE_1600 = (b"\x89PNG\r\n\x1a\n" + P._chunk(b"IHDR", struct.pack(">IIBBBBB", 1600, 1600, 8, 0, 0, 0, 0))
              + P._chunk(b"IDAT", zlib.compress(b"".join(b"\0" + b"\xff" * 1600 for _ in range(1600)), 9))
              + P._chunk(b"IEND", b""))
GOOD_PNG = P.png(GRADIENT)
PLAIN_SONG = P.id3([("TIT2", P.text_frame("no picture"))])
COVER_SONG = P.id3([("APIC", P.apic(GOOD_PNG, mime="image/png"))])
BROKEN_FRONT = P.id3([("APIC", P.apic(P.jpeg(GRADIENT)[:1500])), ("APIC", P.apic(GOOD_PNG, kind=0, mime="image/png"))])
LONG_DESCRIPTION = P.id3([("APIC", P.apic(GOOD_PNG, mime="image/png", description="A long description " * 20))])
STALE_SONG = P.id3([("APIC", P.apic(P.png(band(4, 64), colour="grey"), mime="image/png"))])
V24_PLAIN = P.id3([("TIT2", P.text_frame("Late")), ("APIC", P.apic(P.png(GRADIENT), mime="image/png"))], version=4,
                  plain_sizes=True, padding=256)
CASE_PICTURES = {
    **{f"slow {n}": SLOW for n in range(1, 15)},
    "png 1x1": P.png(RED_1),
    "jpeg 1x1": P.jpeg(RED_1),
    "v2.4 plain sizes": Songs(V24_PLAIN, V24_PLAIN),
    "jpeg cut off": P.jpeg(GRADIENT)[:3000],
    "white png 1600": WHITE_1600,
    "transparent png": P.png(HALF_CLEAR, colour="rgba"),
    "rgb jpeg": P.jpeg(GRADIENT, mode="rgb"),
    "broken front cover": Songs(BROKEN_FRONT, BROKEN_FRONT),
    "long description": Songs(LONG_DESCRIPTION, LONG_DESCRIPTION),
    "fourth song": Songs(PLAIN_SONG, PLAIN_SONG),
    "fourth song, 3 and 4": Songs(PLAIN_SONG, COVER_SONG, joins="fourth song"),
    "thumbnails, files stripped": Songs(PLAIN_SONG, PLAIN_SONG, thumbnails=[band(0), band(0)]),
    "thumbnail over a stale cover": Songs(STALE_SONG, STALE_SONG, thumbnails=[band(1), band(1)]),
    "thumbnail on the second song": Songs(PLAIN_SONG, PLAIN_SONG, thumbnails=[None, band(2)]),
}
# Hold Menu goes to the main menu, Settings highlighted, without Menu's handler, which would stop the run; then
# Settings and Update Album Art again. While the run's slices hold the event loop the wheel's positions arrive
# together and Apple's acceleration moves the list further, so that wheel turns one position at a time.
CASES_SCRIPT = (ENGLISH + TO_ITEM + "press select\nwait 1500ms\nscreenshot running.png\nhold menu 1500ms\nwait 1s\n"
                "screenshot home.png\npress select\nwait 1s\nturn -80\nwait 500ms\n" + "turn 1\nwait 120ms\n" * 49
                + "wait 500ms\n"
                "screenshot item-again.png\npress select\nwait 2500ms\n"
                "screenshot again.png\nwait 45s\nscreenshot result.png\nwait 10s\n")


class AuditCasesInEmulator(unittest.TestCase):
    """Update Album Art on the audit's hard cases, each a late album of two songs, tickets 0153 to 0157. The disk
    also holds Hold Menu, and a whole covers.new made from an older covers.bin, as a copy cut short left it before
    the installer wrote the art again."""

    @classmethod
    def setUpClass(cls):
        for p in (STOCK, EMU, INSTALLER, TESTLIB):
            if not p.exists():
                raise unittest.SkipTest(f"{p} is missing; see core/test_e2e.py")
        W = CASES_WORK
        W.mkdir(parents=True, exist_ok=True)
        area = firmware_area(W)
        library_args = ("--tracks", 30, "--audio")
        run(TESTLIB, *library_args, "--out", W / "library.img")
        volume = W / "volume"
        shutil.rmtree(volume, ignore_errors=True)
        run(TESTLIB, "export", W / "library.img", volume)
        run(INSTALLER, "covers", "--volume", volume)
        covers_bin = volume / "RainbOS/art/covers.bin"
        cls.covers_before = covers_bin.read_bytes()
        stale = W / "stale-covers.new"
        stale.write_bytes(version_1(cls.covers_before))
        cls.names = list(CASE_PICTURES)
        late, songs = list(library_args), {}
        for i, name in enumerate(cls.names):
            path = W / f"case-{i + 1}.bin"
            made = CASE_PICTURES[name]
            if isinstance(made, tuple):
                run(TESTLIB, "jpeg", *made, "--out", path)
            elif isinstance(made, Songs):
                path.write_bytes(P.png(RED_1))
                songs[f"Late Cover {i + 1}"] = made
            else:
                path.write_bytes(made)
            late += ["--late-cover", path]
        ext = ("--add", f"RainbOS/ext/album-art.rbx={W / 'album-art.rbx'}",
               "--add", f"RainbOS/ext/hold-menu.rbx={W / 'hold-menu.rbx'}",
               "--add", f"RainbOS/art/covers.bin={covers_bin}", "--add", f"RainbOS/art/covers.new={stale}")
        run(TESTLIB, *late, *ext, "--out", W / "disk.img", "--db", W / "iTunesDB")
        # The albums whose songs are files made here: the database points at them, beside testlib's.
        db, added, images, ithmb = (W / "iTunesDB").read_bytes(), [], [], b""
        for album, made in songs.items():
            if made.thumbnails:
                mhits = [a for a, name, _ in tracks_of(db) if name == album]
                for mhit, thumb in zip(mhits, made.thumbnails):
                    if thumb is not None:
                        dbid = struct.unpack_from("<Q", db, mhit + 0x70)[0]
                        images.append((100 + len(images), dbid, [(1060, 1, len(ithmb), 320, 320, 640)]))
                        ithmb += P.rgb565(thumb)
            db, paths = retarget(db, album)
            assert len(paths) == len(made.files), (album, paths)
            if made.joins:
                db = rename_album(db, album, f"Late Cover {cls.names.index(made.joins) + 1}")
            for k, (path, data) in enumerate(zip(paths, made.files)):
                f = W / f"song-{len(added)}.bin"
                f.write_bytes(data)
                added += ["--add", f"{path}={f}"]
        cls.ithmb_bytes = len(ithmb)
        if images:
            (W / "ArtworkDB").write_bytes(P.artworkdb(images))
            (W / "F1060_1.ithmb").write_bytes(ithmb)
            added += ["--add", f"iPod_Control/Artwork/ArtworkDB={W / 'ArtworkDB'}",
                      "--add", f"iPod_Control/Artwork/F1060_1.ithmb={W / 'F1060_1.ithmb'}"]
        if added:
            (W / "iTunesDB").write_bytes(db)
            run(TESTLIB, *late, *ext, *added, "--itunesdb", W / "iTunesDB", "--out", W / "disk.img")
        (W / "update.txt").write_text(CASES_SCRIPT)
        shutil.rmtree(W / "update", ignore_errors=True)
        (W / "update").mkdir()
        p = subprocess.run([str(EMU), "--firmware", str(area), "--disk", str(W / "disk.img"), "--board", "0x50013",
                            "--quiet", "--power", "battery", "--script", str(W / "update.txt"), "--out",
                            str(W / "update"), "--save-disk", str(W / "update.img")],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        cls.log = p.stdout

        def cat(path):
            r = subprocess.run([str(TESTLIB), "cat", str(W / "update.img"), path], capture_output=True)
            return r.stdout if r.returncode == 0 else b""
        cls.load = cat("RainbOS/load.txt").decode(errors="replace")
        cls.after = cat("RainbOS/art/covers.bin")
        cls.new_after = cat("RainbOS/art/covers.new")

    def shot(self, png):
        return [row[:160] for row in png_pixels((CASES_WORK / "update" / png).read_bytes())[:128]]

    def picture(self, name):
        n = self.names.index(name) + 1
        return picture_shades(self.after).get(key(f"Late Cover {n}", LATE_ARTIST), "missing")

    def assert_like(self, name, source, ycbcr=False):
        got = self.picture(name)
        self.assertIsInstance(got, bytes, name)
        ours, want = P.block_means(P.shades_to_greys(got)), P.expected_means(source, ycbcr=ycbcr)
        diffs = [abs(a - b) for a, b in zip(ours, want)]
        print(f"{name}: 8 x 8 block means differ by {sum(diffs) / len(diffs):.1f} on average, {max(diffs):.1f} "
              "at most")
        self.assertLessEqual(sum(diffs) / len(diffs), MEAN_TOLERANCE, name)
        self.assertLessEqual(max(diffs), MAX_TOLERANCE, name)

    def test_the_run_finishes_and_writes_a_whole_covers_bin(self):
        self.assertIn("end of script", self.log)
        self.assertIn("album-art: the screen says:", self.load)
        self.assertTrue(header_whole(self.after), self.load)

    def test_a_covers_new_left_from_an_older_covers_bin_does_not_replace_the_installer_s(self):
        self.assertIn("album-art: covers.new was made from another covers.bin; left covers.bin as it is", self.load)
        old, new = covers(self.covers_before), covers(self.after)
        self.assertTrue(any(p is None for p in old.values()), "the installer's file has no-art entries")
        for k, picture in old.items():
            self.assertEqual(new[k], picture)
        self.assertEqual(self.new_after, b"")

    def test_choosing_update_album_art_again_mid_run_shows_the_run_going_on(self):
        # The run's screen, its text where Settings' rows were, and the run not started again.
        self.assertNotEqual(self.shot("item-again.png")[20:], self.shot("again.png")[20:], "the screen shows")
        self.assertIn("album-art: Update Album Art chosen while it runs; its screen shows the run", self.load)
        summaries = re.findall(r"album-art: Update Album Art: .*", self.load)
        self.assertEqual(len(summaries), 1, summaries)
        # One album's songs joined another's.
        self.assertIn(f"of {len(self.names) - 1} new albums", summaries[0])
        self.assertIsInstance(self.picture("slow 1"), bytes)
        self.assertIsInstance(self.picture("slow 14"), bytes)

    def entry(self, name):
        n = self.names.index(name) + 1
        return key(f"Late Cover {n}", LATE_ARTIST) in picture_shades(self.after)

    def test_an_id3v2_4_tag_with_plain_frame_sizes_gives_the_whole_picture(self):
        self.assert_like("v2.4 plain sizes", GRADIENT)

    def test_a_jpeg_cut_off_is_skipped_not_made_into_half_grey_art(self):
        self.assertFalse(self.entry("jpeg cut off"))
        n = self.names.index("jpeg cut off") + 1
        self.assertIn(f"album-art: Late Cover {n}: skipped, a broken JPEG", self.load)

    def test_a_white_png_decoded_at_a_quarter_stays_white(self):
        self.assertEqual(self.picture("white png 1600"), bytes(576))
        self.assertIn("1600 x 1600 PNG at 1/4", self.load)

    def test_transparent_png_areas_come_out_white(self):
        self.assert_like("transparent png", HALF_CLEAR)

    def test_an_rgb_jpeg_is_greyed_from_its_colours(self):
        self.assert_like("rgb jpeg", GRADIENT)

    def test_a_broken_front_cover_gives_way_to_a_good_second_picture(self):
        self.assert_like("broken front cover", GRADIENT)

    def test_a_long_description_is_read_past(self):
        self.assert_like("long description", GRADIENT)

    def test_an_album_whose_first_three_songs_lack_art_takes_the_fourth_s(self):
        self.assert_like("fourth song", GRADIENT)
        self.assertFalse(self.entry("fourth song, 3 and 4"), "its songs joined the other album")

    def test_the_result_counts_the_albums(self):
        n = len(self.names) - 1
        # The JPEG cut off is the one it could not read, which the installer cannot read either.
        self.assertIn(f"album-art: the screen says: {n} new albums. Added art for {n - 1}. Could not read 1.", self.load)

    def test_iopenpod_s_thumbnails_come_first_and_embedded_covers_only_without_one(self):
        # Five 320-pixel thumbnails, 1,024,000 bytes: 250 blocks of 4,096, which HFS+ seeks to the end of with 1
        # (ticket 0204).
        self.assertEqual(self.ithmb_bytes, 1024000)
        self.assert_like("thumbnails, files stripped", band(0))
        self.assert_like("thumbnail over a stale cover", band(1))
        self.assert_like("thumbnail on the second song", band(2))
        n = self.names.index("thumbnail over a stale cover") + 1
        self.assertIn(f"album-art: Late Cover {n}: 320 x 320 thumbnail at 1/1", self.load)
        # Every other album, as Apple syncs them, has no thumbnail and keeps its embedded cover.
        self.assert_like("v2.4 plain sizes", GRADIENT)

    def test_a_picture_one_pixel_square_makes_art_of_its_colour(self):
        for name in ("png 1x1", "jpeg 1x1"):
            with self.subTest(name):
                self.assert_like(name, RED_1, ycbcr=name.startswith("jpeg"))


# ---- More than 64 new albums, ticket 0204 ----------------------------------------------------------------------------

MANY_WORK = WORK / "many"
# 70 late albums, each a flat grey 64-pixel PNG, neighbours far apart so a picture in another album's place shows.
# update.tmp holds 64 pictures in 36,864 bytes, nine 4,096-byte blocks, so on HFS+ the 65th picture's seek lands on
# the end of a file a whole number of blocks long.
MANY_GREYS = [(n * 73) % 256 for n in range(70)]
MANY_SCRIPT = ENGLISH + TO_ITEM + "press select\nwait 60s\nscreenshot result.png\nwait 10s\n"


class ManyNewAlbumsInEmulator(unittest.TestCase):
    """Update Album Art on 70 late albums, more than 64, on the disk format RAINBOW_DISK_FORMAT names."""

    @classmethod
    def setUpClass(cls):
        for p in (STOCK, EMU, INSTALLER, TESTLIB):
            if not p.exists():
                raise unittest.SkipTest(f"{p} is missing; see core/test_e2e.py")
        W = MANY_WORK
        W.mkdir(parents=True, exist_ok=True)
        area = firmware_area(W)
        library_args = ("--tracks", 30, "--audio")
        run(TESTLIB, *library_args, "--out", W / "library.img")
        volume = W / "volume"
        shutil.rmtree(volume, ignore_errors=True)
        run(TESTLIB, "export", W / "library.img", volume)
        run(INSTALLER, "covers", "--volume", volume)
        cls.before = (volume / "RainbOS/art/covers.bin").read_bytes()
        late = list(library_args)
        for n, g in enumerate(MANY_GREYS):
            path = W / f"grey-{n + 1}.png"
            path.write_bytes(P.png(P.flat(64, 64, (g, g, g))))
            late += ["--late-cover", path]
        run(TESTLIB, *late, "--add", f"RainbOS/ext/album-art.rbx={W / 'album-art.rbx'}",
            "--add", f"RainbOS/art/covers.bin={volume / 'RainbOS/art/covers.bin'}", "--out", W / "disk.img")
        (W / "update.txt").write_text(MANY_SCRIPT)
        shutil.rmtree(W / "update", ignore_errors=True)
        (W / "update").mkdir()
        p = subprocess.run([str(EMU), "--firmware", str(area), "--disk", str(W / "disk.img"), "--board", "0x50013",
                            "--quiet", "--power", "battery", "--script", str(W / "update.txt"), "--out",
                            str(W / "update"), "--save-disk", str(W / "update.img")],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        cls.log = p.stdout

        def cat(path):
            r = subprocess.run([str(TESTLIB), "cat", str(W / "update.img"), path], capture_output=True)
            return r.stdout if r.returncode == 0 else b""
        cls.load = cat("RainbOS/load.txt").decode(errors="replace")
        cls.after = cat("RainbOS/art/covers.bin")

    def test_every_new_album_gets_its_own_picture(self):
        # The load log stops at 4 KiB, partway through the albums' lines, so covers.bin tells the result.
        self.assertIn("end of script", self.log)
        self.assertNotIn("could not be written", self.load)
        self.assertTrue(header_whole(self.after), self.load)
        art = picture_shades(self.after)
        self.assertEqual(len(art), len(picture_shades(self.before)) + len(MANY_GREYS))
        for i, g in enumerate(MANY_GREYS):
            with self.subTest(album=i + 1):
                picture = art.get(key(f"Late Cover {i + 1}", LATE_ARTIST))
                self.assertIsInstance(picture, bytes)
                greys = P.block_means(P.shades_to_greys(picture))
                self.assertLessEqual(abs(sum(greys) / len(greys) - g), MEAN_TOLERANCE)


# ---- A library iOpenPod wrote, ticket 0157 ---------------------------------------------------------------------------

IOPENPOD_WORK = WORK / "iopenpod"


class IOpenPodLibraryInEmulator(unittest.TestCase):
    """Update Album Art on a library iOpenPod's own library API wrote for a 4G mono, by iopenpod_library.py: four
    albums whose art is only in iOpenPod's F1060 thumbnails, one of them with a stale cover in its files. Needs an
    iOpenPod checkout in IOPENPOD_SRC and a Python with its dependencies in IOPENPOD_PYTHON; skipped without them."""

    @classmethod
    def setUpClass(cls):
        source, python = os.environ.get("IOPENPOD_SRC"), os.environ.get("IOPENPOD_PYTHON")
        if not source or not python:
            raise unittest.SkipTest("IOPENPOD_SRC and IOPENPOD_PYTHON name an iOpenPod checkout and its Python")
        for p in (STOCK, EMU, INSTALLER, TESTLIB):
            if not p.exists():
                raise unittest.SkipTest(f"{p} is missing; see core/test_e2e.py")
        W = IOPENPOD_WORK
        shutil.rmtree(W, ignore_errors=True)
        W.mkdir(parents=True)
        area = firmware_area(W)
        library = W / "library"
        printed = run(python, HERE / "iopenpod_library.py", source, library)
        cls.bands = {(a, artist): int(n) for a, artist, n in (line.split("|") for line in printed.splitlines()
                                                                if line.count("|") == 2)}
        cls.tracks, _ = library_of(library / "iPod_Control/iTunes/iTunesDB")
        files = [("--add", f"{p.relative_to(library)}={p}") for p in sorted(library.rglob("*")) if p.is_file()
                 and p.name != "iTunesDB"]
        (W / "art-folder.txt").write_text("RainbOS/art, without covers.bin\n")
        run(TESTLIB, "--tracks", 1, "--audio", "--itunesdb", library / "iPod_Control/iTunes/iTunesDB",
            *[x for f in files for x in f], "--add", f"RainbOS/ext/album-art.rbx={W / 'album-art.rbx'}",
            "--add", f"RainbOS/art/folder.txt={W / 'art-folder.txt'}", "--out", W / "disk.img")
        (W / "update.txt").write_text(ENGLISH + TO_ITEM + "press select\nwait 15s\nscreenshot result.png\nwait 10s\n")
        (W / "update").mkdir()
        p = subprocess.run([str(EMU), "--firmware", str(area), "--disk", str(W / "disk.img"), "--board", "0x50013",
                            "--quiet", "--power", "battery", "--script", str(W / "update.txt"), "--out",
                            str(W / "update"), "--save-disk", str(W / "update.img")],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        cls.log = p.stdout
        cat = lambda path: subprocess.run([str(TESTLIB), "cat", str(W / "update.img"), path],  # noqa: E731
                                          capture_output=True).stdout
        cls.load = cat("RainbOS/load.txt").decode(errors="replace")
        cls.after = cat("RainbOS/art/covers.bin")

    def test_every_song_s_album_gets_its_thumbnail_s_art(self):
        self.assertIn("end of script", self.log)
        art = picture_shades(self.after)
        self.assertEqual(len(self.tracks), 12)
        for album, artist in self.tracks.values():
            with self.subTest(album):
                picture = art.get(key(album, artist))
                self.assertIsInstance(picture, bytes, self.load)
                ours = P.block_means(P.shades_to_greys(picture))
                want = P.expected_means(band(self.bands[(album, artist)]))
                diffs = [abs(a - b) for a, b in zip(ours, want)]
                self.assertLessEqual(sum(diffs) / len(diffs), MEAN_TOLERANCE)
                self.assertLessEqual(max(diffs), MAX_TOLERANCE)
        self.assertIn("album-art: the screen says: 4 new albums. Added art for 4.", self.load)


# ---- No RainbOS/art, on FAT32 and on HFS+, ticket 0201 -------------------------------------------------------------

NO_FOLDER_WORK = WORK / "no-art-folder"
# The firmware partition's size, and where the map puts it and the volume, in 512-byte blocks, as in the firmware
# repository's docs/research/hfs-formatted-players.md.
MAP_BLOCKS, FIRMWARE_BYTES = 64, 32 << 20


def apm_disk(hfs, area, out):
    """A disk laid out as a Mac's restore lays out a 4G: an Apple partition map with 512-byte blocks, the firmware in
    Apple_MDFW and `hfs`, an HFS+ volume, in Apple_HFS. Returns where the volume starts, in bytes."""
    volume = hfs.read_bytes()
    at = MAP_BLOCKS * 512 + FIRMWARE_BYTES
    total = at + len(volume)

    def entry(name, kind, start, size, status):
        return struct.pack(">2sHIII32s32sIIII", b"PM", 0, 3, start // 512, size // 512, name, kind, 0, size // 512,
                           status, 0).ljust(512, b"\0")

    with open(out, "wb") as f:
        f.truncate(total)
        f.write(struct.pack(">2sHI", b"ER", 512, total // 512).ljust(512, b"\0"))
        f.write(entry(b"Apple", b"Apple_partition_map", 512, MAP_BLOCKS * 512 - 512, 3))
        f.write(entry(b"firmware", b"Apple_MDFW", MAP_BLOCKS * 512, FIRMWARE_BYTES, 0x33))
        f.write(entry(b"disk", b"Apple_HFS", at, len(volume), 0x40000033))
        f.seek(MAP_BLOCKS * 512)
        f.write(area.read_bytes()[:FIRMWARE_BYTES])
        f.seek(at)
        f.write(volume)
    return at


def attached(image, *options):
    """Attaches a disk image read-only through hdiutil and returns its device."""
    out = run("hdiutil", "attach", "-readonly", "-nobrowse", *options, image)
    return re.search(r"(/dev/disk\d+)", out).group(1)


class NoArtFolderInEmulator(unittest.TestCase):
    """Update Album Art on a player with no RainbOS/art, on a FAT32 volume and on an HFS+ volume behind an Apple
    partition map, as a Mac formats a 4G (ticket 0201). The same library and Album Art, with no folder for the art:
    Late Cover 1, first in Rainbow Test, has a cover, and the other albums none. Each run boots, makes the art from
    Settings, then plays Late Cover 1's song. Building the HFS+ volume and reading it back needs macOS's hdiutil and
    fsck_hfs; the test is skipped without them."""

    @classmethod
    def setUpClass(cls):
        for p in (STOCK, EMU, INSTALLER, TESTLIB):
            if not p.exists():
                raise unittest.SkipTest(f"{p} is missing; see core/test_e2e.py")
        if not shutil.which("hdiutil") or not Path("/sbin/fsck_hfs").exists():
            raise unittest.SkipTest("hdiutil and fsck_hfs make and check the HFS+ volume; they come with macOS")
        W = NO_FOLDER_WORK
        shutil.rmtree(W, ignore_errors=True)
        W.mkdir(parents=True)
        area = firmware_area(W)
        cover = W / "cover.jpg"
        run(TESTLIB, "jpeg", "--side", "300", "--noise", "48", "--out", cover)
        run(TESTLIB, "--tracks", 20, "--audio", "--late-cover", cover, "--add",
            f"RainbOS/ext/album-art.rbx={W / 'album-art.rbx'}", "--out", W / "fat.img", "--db", W / "iTunesDB")
        cls.tracks, cls.playlists = library((W / "iTunesDB").read_bytes())
        volume = W / "volume"
        run(TESTLIB, "export", W / "fat.img", volume)
        assert not (volume / "RainbOS/art").exists()
        mib = sum(p.stat().st_size for p in volume.rglob("*") if p.is_file()) // (1 << 20) + 16
        run("hdiutil", "create", "-ov", "-fs", "HFS+", "-volname", "iPod", "-layout", "NONE", "-srcfolder", volume,
            "-format", "UDTO", "-size", f"{mib}m", W / "hfs")
        cls.hfs_at = apm_disk(W / "hfs.cdr", area, W / "apm.img")
        script = (ENGLISH + TO_ITEM + "press select\nwait 15s\nscreenshot result.png\npress menu\nwait 1s\n"
                  + "press menu\nwait 1s\nturn -40\nwait 300ms\n" + PLAY_FIRST + "screenshot after-1.png\nwait 10s\n")
        (W / "script.txt").write_text(script)
        runs = {}
        for name, disk in (("fat", W / "fat.img"), ("hfs", W / "apm.img")):
            (W / name).mkdir()
            runs[name] = subprocess.Popen(
                [str(EMU), "--firmware", str(area), "--disk", str(disk), "--board", "0x50013", "--quiet", "--power",
                 "battery", "--script", str(W / "script.txt"), "--out", str(W / name), "--save-disk",
                 str(W / f"{name}-after.img")],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        cls.logs = {name: p.communicate()[0] for name, p in runs.items()}
        cls.files = {"fat": {path: subprocess.run([str(TESTLIB), "cat", str(W / "fat-after.img"), path],
                                                  capture_output=True).stdout for path in cls.READ}}
        # The volume the run saved, out of the map, checked and then read through macOS's HFS+ driver.
        hfs = W / "hfs-after.cdr"
        hfs.write_bytes((W / "hfs-after.img").read_bytes()[cls.hfs_at:])
        device = attached(hfs, "-nomount")
        try:
            check = subprocess.run(["/sbin/fsck_hfs", "-n", "-f", device], capture_output=True, text=True)
            cls.fsck = check.returncode, check.stdout + check.stderr
        finally:
            run("hdiutil", "detach", device)
        mount = W / "mnt"
        mount.mkdir()
        device = attached(hfs, "-mountpoint", mount)
        try:
            cls.files["hfs"] = {path: (mount / path).read_bytes() if (mount / path).is_file() else b""
                                for path in cls.READ}
        finally:
            run("hdiutil", "detach", device)

    READ = ("RainbOS/load.txt", "RainbOS/art/covers.bin", "RainbOS/art/covers.new", "RainbOS/art/update.tmp")

    def shot(self, name, png):
        return [row[:160] for row in png_pixels((NO_FOLDER_WORK / name / png).read_bytes())[:128]]

    def load(self, name):
        return self.files[name]["RainbOS/load.txt"].decode(errors="replace")

    def test_every_run_finishes_its_script(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_at_boot_a_missing_folder_counts_as_no_covers_bin(self):
        for name in self.logs:
            with self.subTest(name):
                self.assertIn("album-art: no RainbOS\\art\\covers.bin; Now Playing shows no art", self.load(name))
                self.assertNotIn("could not open covers.bin", self.load(name))

    def test_update_album_art_makes_the_folder_and_writes_covers_bin(self):
        late = key("Late Cover 1", LATE_ARTIST)
        for name in self.logs:
            with self.subTest(name):
                self.assertNotIn("covers.bin NOT written", self.load(name))
                data = self.files[name]["RainbOS/art/covers.bin"]
                self.assertTrue(header_whole(data), self.load(name))
                art = covers(data)
                self.assertIsNotNone(art[late])
                self.assertEqual(sum(p is not None for p in art.values()), 1)
                self.assertEqual(self.files[name]["RainbOS/art/covers.new"], b"")
                self.assertEqual(self.files[name]["RainbOS/art/update.tmp"], b"")

    def test_now_playing_shows_the_new_art(self):
        self.assertEqual(self.tracks[self.playlists["Rainbow Test"][0]], ("Late Cover 1", LATE_ARTIST))
        for name in self.logs:
            with self.subTest(name):
                art = covers(self.files[name]["RainbOS/art/covers.bin"])[key("Late Cover 1", LATE_ARTIST)]
                shot = self.shot(name, "after-1.png")
                self.assertEqual([shot[ART_Y + y][ART_X:ART_X + SIDE] for y in range(SIDE)], art)

    def test_both_volumes_end_with_the_same_art(self):
        self.assertEqual(self.files["fat"]["RainbOS/art/covers.bin"], self.files["hfs"]["RainbOS/art/covers.bin"])

    def test_the_hfs_plus_volume_checks_clean_after_the_run(self):
        code, said = self.fsck
        self.assertEqual(code, 0, said)
        self.assertIn("appears to be OK", said)


if __name__ == "__main__":
    unittest.main(verbosity=2)
