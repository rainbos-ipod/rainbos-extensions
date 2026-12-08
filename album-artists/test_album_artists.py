#!/usr/bin/env python3
"""End-to-end check of the Album Artists extension in rainbow-emu.

    python3 album-artists/test_album_artists.py

Builds the core, the extension and a firmware area with the core through the installer's command line, then boots
the area in rainbow-emu four times at once on testlib disks:

- ext: 100 tracks and the extension. Opens Music, Album Artists and Yarfapa Dunpa, goes back to Music with Menu,
  then opens Artists and Yarfapa Dunpa there.
- plain: the same 100 tracks and inputs with no extension, which open Albums and an album instead.
- safe: the ext disk with Menu+Play held from reset. Opens Music.
- big: 1500 tracks and the extension. Over 1024 of them have an album artist, so the extension's map of them grows
  past its first block. Opens Album Artists and its first album artist.

The test reads each library's album artists from the iTunesDB that testlib writes, compares them with the
extension's log in RainbOS/load.txt and with the saved screens. Needs what core/test_e2e.py needs, found the same
way by core/paths.py. Everything it writes goes under build/album-artists.
"""

import shutil
import struct
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from firmware import CORE, ROOT  # noqa: E402
from paths import EMU, INSTALLER, STOCK, TESTLIB  # noqa: E402
from test_e2e import AREA_BYTES, run, screen_rows  # noqa: E402

WORK = ROOT / "build/album-artists"
TRACKS = 100
BIG_TRACKS = 1500
# The extension's map of tracks with an album artist starts with room for this many.
FIRST_CAPACITY = 1024
# rainbow-emu saves 132 rows of the LCD controller's memory; the screen shows the first 128, and the rest can
# differ between runs.
SCREEN = range(128)


def turns(rows):
    """Moves a list by rows, down if positive. Five wheel positions move one row, once the first four after boot
    have been spent, as MUSIC does; positions left over count towards the next turn, either way."""
    return f"turn {5 if rows > 0 else -5}\nwait 300ms\n" * abs(rows)


# Choose English, then Music, whose rows are Playlists, Artists, then Album Artists with the extension. Then spend
# the wheel's first four positions, which move nothing.
MUSIC = "wait 12s\npress select\nwait 1s\npress select\nwait 1s\nscreenshot music.png\nturn 4\nwait 300ms\n"
OPEN = "press select\nwait 1500ms\n"
# The third Music row, Album Artists or else Albums, and its fifth row, Yarfapa Dunpa or else an album; Menu twice
# back to Music, and up to Artists. Both runs browse alike, so that the wheel stands the same when they reach
# Artists. The first turn after Menu loses a position, so going up one row takes 9, and the 3 that leaves owed are
# paid back. Turning in Apple's Artists screen and then opening it again costs its first row a position more, in
# stock too, and Album Artists is that screen; so the first turn down Artists is 8, which moves one row either way.
# Yarfapa Dunpa is the sixth artist under Artists, after All.
BROWSE = ("wait 2s\n" + MUSIC + turns(2) + OPEN + "screenshot list.png\n" + turns(5) + OPEN
          + "screenshot albums.png\npress menu\nwait 1500ms\npress menu\nwait 1500ms\nturn -9\nwait 300ms\n"
          + "turn 3\nwait 300ms\n" + OPEN + "screenshot artists.png\nturn 8\nwait 300ms\n" + turns(5) + OPEN
          + "screenshot artist.png\nwait 12s\n")
# Album Artists on the big disk, then its first album artist, Anistam.
BIG = "wait 2s\n" + MUSIC + turns(2) + OPEN + turns(1) + OPEN + "screenshot albums.png\nwait 2s\n"
# Menu+Play held for the same first 2 s, as in core/test_e2e.py.
SAFE = "down menu\ndown play\nwait 2s\nup menu\nup play\n" + MUSIC + "wait 12s\n"

# SHA-256 of the screens' pixels. We checked each screenshot by eye and recorded its hash; the test keeps only the
# hashes. The Music screen reads Playlists, Artists, Album Artists, Albums, Songs, Podcasts, with Playlists highlighted;
# the list, titled Album Artists, reads All, Müño, The Renkael Mülé, Saros, Various Artists, Yarfapa Dunpa; Yarfapa
# Dunpa's albums read All, Anlé Quinis, Halfanes Kelmor, Xohalka Dunor.
MUSIC_SCREEN = "5e089e5c517f3da2300996923eda7e5bff1bdb265fbe6656b370d00550ba3016"
LIST_SCREEN = "4489e3719823a157d83fef87d5c4f7f72a76eb274d9390db876c4de10f799f63"
ALBUMS_SCREEN = "824d63f507f7567709bf659283f9c9d5c4333cd4ec9320c7524766b1ffe43be2"
# On the big disk, Anistam's albums read All, Isyar Halwyn, Lésel Ultor.
BIG_ALBUMS_SCREEN = "5d42923162be7eb4db02dace48ad059753f08121d0921c2d4eb5a9b3a0df8109"


def tracks(db):
    """The strings of each track of an iTunesDB that this test reads: kinds 3, 4 and 22."""
    def u32(at):
        return struct.unpack_from("<I", db, at)[0]
    at = 0
    while (at := db.find(b"mhit", at)) >= 0:
        header, length, count = u32(at + 4), u32(at + 8), u32(at + 12)
        strings, q = {}, at + header
        for _ in range(count):
            assert db[q:q + 4] == b"mhod", hex(q)
            kind = u32(q + 12)
            if kind in (3, 4, 22):
                strings[kind] = db[q + 40:q + 40 + u32(q + 28)].decode("utf-16-le")
            q += u32(q + 8)
        yield strings
        at += length


def albums_by_album_artist(db):
    """Each album artist of an iTunesDB with its albums. A track's album artist is its kind 22 string, or its kind 4
    where it has none; its album is kind 3."""
    out = {}
    for strings in tracks(db):
        out.setdefault(strings.get(22) or strings[4], set()).add(strings[3])
    return out


class AlbumArtistsInEmulator(unittest.TestCase):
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

        plain_disk, ext_disk = WORK / "lib100.img", WORK / "lib100-ext.img"
        run(TESTLIB, "--tracks", TRACKS, "--db", WORK / "iTunesDB", "--out", plain_disk)
        run(TESTLIB, "--tracks", TRACKS, "--add", f"RainbOS/ext/album-artists.rbx={WORK / 'album-artists.rbx'}",
            "--out", ext_disk)
        big_disk = WORK / "lib1500-ext.img"
        run(TESTLIB, "--tracks", BIG_TRACKS, "--db", WORK / "iTunesDB-1500",
            "--add", f"RainbOS/ext/album-artists.rbx={WORK / 'album-artists.rbx'}", "--out", big_disk)
        cls.db = (WORK / "iTunesDB").read_bytes()
        cls.big_db = (WORK / "iTunesDB-1500").read_bytes()

        def start(name, script, disk):
            (WORK / f"{name}.txt").write_text(script)
            out = WORK / name
            shutil.rmtree(out, ignore_errors=True)
            (WORK / f"{name}.img").unlink(missing_ok=True)
            out.mkdir()
            return subprocess.Popen(
                [str(EMU), "--firmware", str(area), "--disk", str(disk), "--board", "0x50013", "--quiet",
                 "--power", "battery", "--script", str(WORK / f"{name}.txt"), "--out", str(out),
                 "--save-disk", str(WORK / f"{name}.img")],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

        cls.logs, cls.loads = {}, {}
        runs = {name: start(name, script, disk) for name, script, disk in (
            ("ext", BROWSE, ext_disk), ("plain", BROWSE, plain_disk), ("safe", SAFE, ext_disk),
            ("big", BIG, big_disk))}
        for name, p in runs.items():
            output = p.communicate()[0]
            log = WORK / name / "run.log"
            cls.logs[name] = output + (log.read_text() if log.exists() else "")
            r = subprocess.run([str(TESTLIB), "cat", str(WORK / f"{name}.img"), "RainbOS/load.txt"],
                               capture_output=True, text=True)
            cls.loads[name] = r.stdout if r.returncode == 0 else None

    def load(self, name):
        r = self.loads[name]
        self.assertIsNotNone(r, f"no RainbOS/load.txt on the {name} disk\n{self.logs[name]}")
        return r

    def screen(self, name, shot):
        return screen_rows((WORK / name / shot).read_bytes(), SCREEN)

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_the_music_menu_shows_album_artists_after_artists(self):
        self.assertIn("album-artists: Music has Album Artists after Artists", self.load("ext"))
        self.assertEqual(self.screen("ext", "music.png"), MUSIC_SCREEN)

    def test_the_list_holds_the_librarys_distinct_album_artists_in_order(self):
        expected = len(albums_by_album_artist(self.db))
        self.assertIn(f"album-artists: {expected} album artists", self.load("ext"))
        self.assertEqual(self.screen("ext", "list.png"), LIST_SCREEN)

    def test_choosing_an_album_artist_shows_only_its_albums(self):
        # What the recorded screen was checked against.
        self.assertEqual(albums_by_album_artist(self.db)["Yarfapa Dunpa"],
                         {"Anlé Quinis", "Halfanes Kelmor", "Xohalka Dunor"})
        self.assertEqual(self.screen("ext", "albums.png"), ALBUMS_SCREEN)

    def test_a_library_with_more_album_artist_tracks_than_the_first_block_lists_them_all(self):
        self.assertGreater(sum(22 in t for t in tracks(self.big_db)), FIRST_CAPACITY)
        expected = len(albums_by_album_artist(self.big_db))
        self.assertIn(f"album-artists: {expected} album artists", self.load("big"))
        self.assertEqual(albums_by_album_artist(self.big_db)["Anistam"], {"Isyar Halwyn", "Lésel Ultor"})
        self.assertEqual(self.screen("big", "albums.png"), BIG_ALBUMS_SCREEN)

    def test_artists_is_unchanged_after_menu_leaves_album_artists(self):
        for shot in ("artists.png", "artist.png"):
            self.assertEqual(self.screen("ext", shot), self.screen("plain", shot), shot)

    def test_holding_menu_and_play_boots_the_stock_music_menu_with_no_extension_loaded(self):
        load = self.load("safe")
        self.assertIn("safe boot: held, no extensions loaded", load)
        self.assertNotIn("load ", load)
        self.assertNotIn("album-artists", load)
        self.assertEqual(self.screen("safe", "music.png"), self.screen("plain", "music.png"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
