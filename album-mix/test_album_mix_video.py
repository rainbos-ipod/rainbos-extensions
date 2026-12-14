#!/usr/bin/env python3
"""End-to-end check of Album Mix on the iPod Video in rainbow-emu (ticket 0244).

    RAINBOS_MODEL=ipod-video-5g python3 album-mix/test_album_mix_video.py
    RAINBOS_MODEL=ipod-video-5-5g python3 album-mix/test_album_mix_video.py

The Video's counterpart of test_album_mix.py, for the model RAINBOS_MODEL names; it skips for any other.
videotest.py says what it needs. 1.3 has 3.1.1's hidden mode behind the settings byte + 0x93, and rainbos-video's
core fixes its inner shuffle (ticket 0242). Every run's firmware has a test patch, never part of the core, that makes
the seed read 0x55c answer 0x1e3779b1, as rainbos-video's core/test_shuffle.py does, so runs on different firmware
shuffle alike. On a 40-track library of four albums (8, 10, 10 and 12 one-second songs):

- settings: opens Settings, goes down to Album Mix after Shuffle, screenshots it, chooses it and screenshots it again.
  again: the next boot of the disk that run saved, screenshotting the row.
- mix: Album Mix on (its file on the disk), Shuffle set to Albums, Shuffle Songs, and Next through all 40 songs,
  saving Now Playing each time. hidden: the same on the core with no extension and the byte + 0x93 read as 1. Album
  Mix plays what the hidden mode plays: every album whole, its songs shuffled, every song once.
- albums: Album Mix off, the same steps; none: the core with no extension. Shuffle Albums plays as without Album
  Mix, each album whole and in order. (The core's own shuffle fixes against stock are rainbos-video's
  core/test_shuffle.py's. On the 5.5G, stock with the same seed patch played the albums in another order than the
  core; the cause was not traced, so the order is compared with the core alone.)

Everything it writes goes under build/album-mix-<model>.
"""

import hashlib
import json
import struct
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from videotest import (BOOT, MODEL, ROOT, STOCK, TESTLIB, TO_SETTINGS, TOGGLE, VALUE_COLUMNS,  # noqa: E402
                       FIRMWARE, build, cat, changed_pixels, clean, emulate, png_pixels, run, skip_unless_video,
                       to_row)

WORK = ROOT / f"build/album-mix-{MODEL}"
TRACKS = 40
ALBUMS = 4
# Settings' rows: About, Main Menu, Shuffle, then Album Mix, the fourth, at rows 96 to 119 of the screen.
ALBUM_MIX_ROW = 3
ROW_PIXELS = range(24 + 24 * ALBUM_MIX_ROW, 48 + 24 * ALBUM_MIX_ROW)
TO_ALBUM_MIX = TO_SETTINGS + to_row(ALBUM_MIX_ROW)
# The file: "RBS1", the value and its complement.
MAGIC = 0x31534252
# The test patches: the seed read 0x55c becomes `ldr r0, [pc]`, `bx lr` and the seed; for hidden, the shuffle's
# start reads + 0x93 as 1 (`mov r3, #1` at 0xb4120).
SEED_READ = 0x55C
SEED = 0x1E3779B1
HIDDEN_READ = 0xB4120
# Settings, then Shuffle, its third row, twice to Albums; back to the main menu and down one row from Settings to
# Shuffle Songs; then Next through the songs, saving Now Playing. As rainbos-video's core/test_shuffle.py.
ALBUMS_SETTING = ("turn 21\nwait 500ms\npress select\nwait 1s\nturn 11\nwait 500ms\npress select\nwait 500ms\n"
                  "press select\nwait 500ms\npress menu\nwait 1s\nturn 6\nwait 500ms\n")
PLAY = "press select\nwait 500ms\n" + "".join(f"screenshot n{i:02d}.png\npress next\nwait 200ms\n"
                                             for i in range(1, TRACKS + 1))
SHUFFLE = BOOT + ALBUMS_SETTING + PLAY
# Now Playing's title and album rows.
TITLE_ROWS = range(75, 95)
ALBUM_ROWS = range(133, 153)


def test_patch(stock, hidden):
    """A patch of the test's own instructions, each write checked against the stock bytes it replaces."""
    from models import model  # rainbos-tools' models.py, which firmware.py puts on sys.path
    m = model(MODEL)
    osos = stock[m.image_at:m.image_at + m.image_len]
    writes = []

    def write(offset, data):
        writes.append({"image": "osos", "offset": f"{offset:#x}", "data": data.hex(),
                       "expect_sha256": hashlib.sha256(osos[offset:offset + len(data)]).hexdigest()})

    write(SEED_READ, struct.pack("<III", 0xE59F0000, 0xE12FFF1E, SEED))
    if hidden:
        write(HIDDEN_READ, struct.pack("<I", 0xE3A03001))
    return {"format": 1, "name": "album mix test", "stock_sha256": hashlib.sha256(stock).hexdigest(), "writes": writes}


def image(name, patches):
    out = WORK / f"{name}.bin"
    run(sys.executable, FIRMWARE / "tools/firmware_image.py", "--stock", STOCK,
        *(a for p in patches for a in ("--patch", p)), "--out", out)
    return out


def row_hash(pixels, rows):
    return hashlib.sha256(b"".join(pixels[y] for y in rows)).hexdigest()


class AlbumMixOnTheVideo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        skip_unless_video()
        build(WORK, (HERE,))
        stock = STOCK.read_bytes()
        for name, hidden in (("seed", False), ("hidden", True)):
            (WORK / f"{name}.json").write_text(json.dumps(test_patch(stock, hidden)))
        core, seed, hidden = WORK / "core/rainbos-core.json", WORK / "seed.json", WORK / "hidden.json"
        images = {"core": image("core-seed", [core, seed]), "hidden": image("core-hidden", [core, hidden])}
        ext = f"RainbOS/ext/album-mix.rbx={WORK / 'album-mix.rbx'}"
        for value in (0, 1):
            (WORK / f"albummix{value}.set").write_bytes(struct.pack("<III", MAGIC, value, value ^ 0xFFFFFFFF))
        library = ("--tracks", TRACKS, "--audio")
        run(TESTLIB, *library, "--add", ext, "--out", WORK / "ext.img")
        for value in (0, 1):
            run(TESTLIB, *library, "--add", ext, "--add", f"RainbOS/albummix.set={WORK / f'albummix{value}.set'}",
                "--out", WORK / f"set{value}.img")
        run(TESTLIB, *library, "--out", WORK / "plain.img")
        groups = [("core", {"settings": ("ext.img", BOOT + TO_ALBUM_MIX + "screenshot off.png\n" + TOGGLE
                                         + "screenshot on.png\n"),
                            "mix": ("set1.img", SHUFFLE), "albums": ("set0.img", SHUFFLE),
                            "none": ("plain.img", SHUFFLE)}),
                  ("hidden", {"hidden": ("plain.img", SHUFFLE)})]
        cls.logs, cls.loads = {}, {}
        with ThreadPoolExecutor(len(groups)) as pool:
            for logs, loads in pool.map(lambda g: emulate(WORK, images[g[0]], g[1]), groups):
                cls.logs.update(logs)
                cls.loads.update(loads)
        logs, loads = emulate(WORK, images["core"], {"again": ("settings.img", BOOT + TO_ALBUM_MIX
                                                                + "screenshot again.png\n")})
        cls.logs.update(logs)
        cls.loads.update(loads)
        cls.saved = cat(WORK, WORK / "settings.img", "RainbOS/albummix.set")
        cls.order = {}
        for name in ("mix", "hidden", "albums", "none"):
            titles, albums = [], []
            for i in range(1, TRACKS + 1):
                shot = WORK / name / f"n{i:02d}.png"
                pixels, _ = png_pixels(shot.read_bytes()) if shot.exists() else ([b""] * 240, 3)
                titles.append(row_hash(pixels, TITLE_ROWS))
                albums.append(row_hash(pixels, ALBUM_ROWS))
            cls.order[name] = titles, albums

    @classmethod
    def tearDownClass(cls):
        clean(WORK)

    def runs(self, name):
        """The album of each song in play order, as runs of the same album."""
        albums = self.order[name][1]
        return [a for i, a in enumerate(albums) if i == 0 or albums[i - 1] != a]

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_the_extension_loads_and_adds_its_row(self):
        for name in ("settings", "mix", "albums"):
            with self.subTest(name):
                self.assertNotIn("refuse", self.loads[name])
                self.assertIn("load album-mix.rbx", self.loads[name])
        self.assertIn("album-mix: Album Mix after Shuffle, Off", self.loads["settings"])
        self.assertIn("album-mix: Album Mix after Shuffle, On", self.loads["mix"])

    def test_choosing_the_row_changes_its_value_and_saves_it(self):
        changed = changed_pixels(WORK / "settings/off.png", WORK / "settings/on.png")
        self.assertTrue(changed)
        self.assertTrue(all(y in ROW_PIXELS and x in VALUE_COLUMNS for y, x in changed), sorted(changed)[:5])
        self.assertEqual(self.saved, struct.pack("<III", MAGIC, 1, 0xFFFFFFFE))

    def test_the_value_survives_a_restart(self):
        self.assertIn("album-mix: Album Mix after Shuffle, On", self.loads["again"])
        self.assertFalse(changed_pixels(WORK / "again/again.png", WORK / "settings/on.png"))

    def test_album_mix_plays_each_album_whole_with_its_songs_shuffled(self):
        titles, _ = self.order["mix"]
        runs = self.runs("mix")
        self.assertEqual(len(set(titles)), TRACKS)
        self.assertEqual(len(runs), ALBUMS)
        self.assertEqual(len(set(runs)), ALBUMS)
        self.assertNotEqual(titles, self.order["albums"][0], "the songs inside the albums are shuffled")

    def test_album_mix_plays_what_the_hidden_mode_plays(self):
        self.assertEqual(self.order["mix"], self.order["hidden"])

    def test_with_album_mix_off_shuffle_albums_plays_as_without_the_extension(self):
        self.assertEqual(len(set(self.order["albums"][0])), TRACKS)
        self.assertEqual(len(self.runs("albums")), ALBUMS)
        self.assertEqual(self.order["albums"], self.order["none"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
