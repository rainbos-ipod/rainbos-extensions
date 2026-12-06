#!/usr/bin/env python3
"""End-to-end check of the Album Art extension in rainbow-emu.

    python3 extensions/album-art/test_album_art.py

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
Now Playing is on screen.

Needs what core/test_e2e.py needs, found the same way by core/paths.py, and a release build of rainbow-installer
with the covers command. Everything it writes goes under build/album-art.
"""

import re
import shutil
import struct
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
CORE = HERE.parent.parent / "core"
sys.path.insert(0, str(CORE))
from paths import EMU, INSTALLER, REPO, STOCK, TESTLIB  # noqa: E402
from test_e2e import AREA_BYTES, png_pixels, run  # noqa: E402

WORK = REPO / "build/album-art"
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

OPEN = "press select\nwait 1s\n"
# Choose English, then Music, Playlists, Rainbow Test, and its first song; pause it at once, since each song lasts a
# second.
SCRIPT = ("wait 12s\n" + OPEN * 4 + "press select\nwait 300ms\npress play\nwait 1s\n"
          + f"probe-at {APPLE_ALLOC:#x} heap\nprobe-at {APPLE_FREE:#x} heap\n"
          + "screenshot np-01.png\n"
          + "".join(f"press next\nwait 800ms\nscreenshot np-{i:02}.png\n" for i in range(2, SONGS + 1)))


# ---- The library, read independently of the extension -------------------------------------------------------------

def u32(b, at):
    return struct.unpack_from("<I", b, at)[0]


def children(db, at, end):
    """The chunks from `at` to `end`: each a tag, header length at +4 and total length at +8, except mhlt and mhlp,
    which are headers only and whose children follow them."""
    while at < end:
        tag, header = db[at:at + 4], u32(db, at + 4)
        total = header if tag in (b"mhlt", b"mhlp") else u32(db, at + 8)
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
        cls.logs, cls.loads = {}, {}
        for name, p in runs.items():
            output = p.communicate()[0]
            log = WORK / name / "run.log"
            cls.logs[name] = output + (log.read_text() if log.exists() else "")
            r = subprocess.run([str(TESTLIB), "cat", str(WORK / f"{name}.img"), "RainbOS/load.txt"],
                               capture_output=True, text=True)
            cls.loads[name] = r.stdout if r.returncode == 0 else ""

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

    def test_free_heap_stays_within_the_margin(self):
        lowest, control = self.lowest_heap("ext"), self.lowest_heap("control")
        self.assertGreaterEqual(lowest, control - MARGIN)
        self.assertGreaterEqual(lowest, FLOOR)


if __name__ == "__main__":
    unittest.main(verbosity=2)
