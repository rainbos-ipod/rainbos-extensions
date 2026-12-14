#!/usr/bin/env python3
"""End-to-end check of Album Artists on the iPod Video in rainbow-emu (ticket 0260).

    RAINBOS_MODEL=ipod-video-5g python3 album-artists/test_album_artists_video.py
    RAINBOS_MODEL=ipod-video-5-5g python3 album-artists/test_album_artists_video.py

The Video's counterpart of test_album_artists.py, for the model RAINBOS_MODEL names; it skips for any other.
videotest.py says what it needs. The runs, on the core with and without the extension on its disk:

- ext: Music, which reads Playlists, Artists, Album Artists, Albums and on; Album Artists, its sixth row, Yarfapa
  Dunpa; Menu twice, back to Music; up to Artists and its sixth row, The Renkael Mülé.
- plain: the same steps on a disk without the extension, where Music's third row is Albums; both runs come back to
  Artists the same way.
- safe: Menu and Play held from reset, then Music.
- big: Album Artists on a 1,500-track library, more tracks with an album artist than the extension's first block
  holds, and its first album artist, Anistam.

Everything it writes goes under build/album-artists-<model>.
"""

import hashlib
import struct
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from videotest import (BOOT, MODEL, ROOT, TESTLIB, build, clean, emulate, png_pixels, run,  # noqa: E402
                       skip_unless_video)

WORK = ROOT / f"build/album-artists-{MODEL}"
TRACKS = 100
BIG_TRACKS = 1500
# The extension's map of tracks with an album artist starts with room for this many.
FIRST_CAPACITY = 1024

# From the main menu after boot, Music, turned to its top. A row is four wheel positions.
MUSIC = BOOT + "press select\nwait 1s\nscreenshot music.png\nturn -40\nwait 300ms\n"
OPEN = "press select\nwait 1500ms\n"


def rows(n):
    return f"turn {4 * n}\nwait 300ms\n"


BROWSE = (MUSIC + rows(2) + OPEN + "screenshot list.png\n" + rows(5) + OPEN + "screenshot albums.png\n"
          + "press menu\nwait 1500ms\npress menu\nwait 1500ms\n" + rows(-1) + OPEN + "screenshot artists.png\n"
          + rows(5) + OPEN + "screenshot artist.png\n")
BIG = MUSIC + rows(2) + "press select\nwait 3s\n" + rows(1) + OPEN + "screenshot albums.png\n"
SAFE = "down menu\ndown play\nwait 2s\nup menu\nup play\n" + MUSIC

# SHA-256 of the screens' pixels, the battery icon left out. We checked each screenshot by eye and recorded its hash.
# Music reads Playlists, Artists, Album Artists, Albums, Songs, Podcasts, Genres, Composers, Audiobooks, with
# Playlists highlighted, and on the 5.5G a scroll bar for Search after them; the list, titled Album Artists, reads All, Müño, The Renkael Mülé, Saros, Various Artists,
# Yarfapa Dunpa; Yarfapa Dunpa's albums read All, Anlé Quinis, Halfanes Kelmor, Xohalka Dunor. On the big disk,
# Anistam's albums read All, Isyar Halwyn, Lésel Ultor.
MUSIC_SCREEN = {"ipod-video-5g": "498c59f57a0b34266021c1abf834b6f72d74906f6acac18c064b848b83ffa00c",
                "ipod-video-5-5g": "b42424db6083d8b898ee09788df7e78bfe5f3dbe92e241555b82a6d22137a4c8"}.get(MODEL)
LIST_SCREEN = "e1dc4372b5e34358d1494959cf187ee6b734ac11f006c0d5e17e88e3d2366aaf"
ALBUMS_SCREEN = "76568245411f8ab8c402269b6cd1db3e34bc54abadd6a804fe00bcd83529675b"
BIG_ALBUMS_SCREEN = "36b8ee159424e751214ecb145d4824aa6ae1619d763c2985e7c999aa21c56ef5"

# The battery icon, at the title bar's right.
BATTERY = (range(0, 24), range(280, 320))


def screen_hash(png):
    pixels, channels = png_pixels(png.read_bytes())
    out = bytearray()
    for y, row in enumerate(pixels):
        if y in BATTERY[0]:
            row = row[:BATTERY[1].start * channels] + row[BATTERY[1].stop * channels:]
        out += row
    return hashlib.sha256(out).hexdigest()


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


class AlbumArtistsOnTheVideo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        skip_unless_video()
        image = build(WORK, (HERE,))
        ext = f"RainbOS/ext/album-artists.rbx={WORK / 'album-artists.rbx'}"
        run(TESTLIB, "--tracks", TRACKS, "--db", WORK / "iTunesDB", "--out", WORK / "lib100.img")
        run(TESTLIB, "--tracks", TRACKS, "--add", ext, "--out", WORK / "lib100-ext.img")
        run(TESTLIB, "--tracks", BIG_TRACKS, "--db", WORK / "iTunesDB-1500", "--add", ext,
            "--out", WORK / "lib1500-ext.img")
        cls.db = (WORK / "iTunesDB").read_bytes()
        cls.big_db = (WORK / "iTunesDB-1500").read_bytes()
        cls.logs, cls.loads = emulate(WORK, image, {
            "ext": ("lib100-ext.img", BROWSE), "plain": ("lib100.img", BROWSE), "safe": ("lib100-ext.img", SAFE),
            "big": ("lib1500-ext.img", BIG)})

    @classmethod
    def tearDownClass(cls):
        clean(WORK)

    def load(self, name):
        r = self.loads[name]
        self.assertIsNotNone(r, f"no RainbOS/load.txt on the {name} disk\n{self.logs[name]}")
        return r

    def screen(self, name, shot):
        return screen_hash(WORK / name / shot)

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_the_music_menu_shows_album_artists_after_artists(self):
        self.assertNotIn("refuse", self.load("ext"))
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
