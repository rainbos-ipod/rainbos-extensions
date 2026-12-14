#!/usr/bin/env python3
"""End-to-end check of the Search extension in rainbow-emu, on the Video 5G and 5.5G.

    python3 search/test_search.py

The Video's extensions build against rainbos-video, so this runs with RAINBOS_MODEL set to ipod-video-5g, its default
here; with RAINBOS_MODEL naming a model that isn't a Video it skips. Builds the core and Search for each Video, builds
firmware images with rainbos-video's tools/firmware_image.py, and boots them in rainbow-emu five times at once on a
20-track testlib disk whose songs are 10-second tones:

- 5g-stock, 5g-core: Apple's 1.3 and the core alone on a 5G board (`--model video5g`, board revision 0xb0005). Each
  opens Music and turns to its last row. Neither shows Search.
- 5g-search: the core and Search on the 5G board. It opens Music and turns to its last row, opens Search, types "a",
  goes to DONE and opens the results, then plays the first result.
- 5.5g-stock, 5.5g-search: the same on a 5.5G board (`--model video`, board revision 0xb0011), with Apple's 1.3 and
  with the core and Search built for the 5.5G.

Apple's 1.3 on the 5.5G board shows Search, so its screens are what Search must give the 5G: each screen of the
5g-search run must equal the 5.5G's, and each screen of the 5.5g-search run too. Checked by eye on 2026-12-14: Music's
last row is Search; typing "a" lists 11 matches, songs and albums, with "11" beside the field; Search Results: 11
lists them; and the first result, the song Fanesis Morlo, opens Now Playing, "1 of 1".

Needs what rainbos-video's core/test_e2e.py needs, found the same way by its core/paths.py. Everything it writes goes
under build/search.
"""

import os
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

os.environ.setdefault("RAINBOS_MODEL", "ipod-video-5g")
if not os.environ["RAINBOS_MODEL"].startswith("ipod-video-"):
    print(f"search is for the Video; RAINBOS_MODEL is {os.environ['RAINBOS_MODEL']}, so this test is skipped")
    sys.exit(0)

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from firmware import CORE, ROOT  # noqa: E402
from paths import EMU, MODEL_5G, MODEL_55G, STOCK, TESTLIB, build_ext  # noqa: E402
from test_e2e import Emulator, cat, firmware_image, png_pixels, run  # noqa: E402

WORK = ROOT / "build/search"
# English at the first-boot Language menu, then Music, then past its last row: Search on a player that shows it,
# Audiobooks on one that doesn't.
MUSIC = ("wait 5s\npress select\nwait 2s\npress select\nwait 2s\nturn 60\nwait 1500ms\n"
         "screenshot music.png\n")
# Search; "a", the letter the picker starts on; DONE, at the picker's end; the first result.
SEARCH = ("press select\nwait 2s\npress select\nwait 2s\nscreenshot typed.png\nturn 200\nwait 1s\npress select\n"
          "wait 2s\nscreenshot results.png\npress select\nwait 1s\nscreenshot playing.png\n")
SCREENS = ("music.png", "typed.png", "results.png", "playing.png")
# Now Playing above its progress bar: the counter and the song, artist and album rows. The bar and the times below it
# follow the clock.
PLAYING_ROWS = range(170)


def screen(run_dir, name):
    pixels, _ = png_pixels((run_dir / name).read_bytes())
    return pixels[:len(PLAYING_ROWS)] if name == "playing.png" else pixels


class SearchInEmulator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for p in (EMU, TESTLIB, *STOCK.values()):
            if not p.exists():
                raise unittest.SkipTest(f"{p} is missing; see rainbos-video's core/test_e2e.py")
        WORK.mkdir(parents=True, exist_ok=True)
        disk = WORK / "disk.img"
        run(TESTLIB, "--tracks", 20, "--tone", 440, "--seconds", 10, "--out", disk)
        areas = {}
        for model in (MODEL_5G, MODEL_55G):
            work = WORK / model
            work.mkdir(exist_ok=True)
            run(sys.executable, CORE / "build.py", "--stock", STOCK[model], "--out", work / "core")
            run(sys.executable, *build_ext(model), "--stock", STOCK[model], "--out", work, HERE)
            areas[model] = firmware_image(STOCK[model], work / "core/rainbos-core.json", work / "area.bin")
            run(TESTLIB, "--tracks", 20, "--tone", 440, "--seconds", 10, "--add",
                f"RainbOS/ext/search.rbx={work / 'search.rbx'}", "--out", work / "search.img")
        cls.emu = Emulator(WORK)
        cls.disks = {}
        jobs = [("5g-stock", MODEL_5G, STOCK[MODEL_5G], disk, MUSIC),
                ("5g-core", MODEL_5G, areas[MODEL_5G], disk, MUSIC),
                ("5g-search", MODEL_5G, areas[MODEL_5G], WORK / MODEL_5G / "search.img", MUSIC + SEARCH),
                ("5.5g-stock", MODEL_55G, STOCK[MODEL_55G], disk, MUSIC + SEARCH),
                ("5.5g-search", MODEL_55G, areas[MODEL_55G], WORK / MODEL_55G / "search.img", MUSIC + SEARCH)]

        def boot(job):
            name, model, firmware, image, script = job
            cls.disks[name] = cls.emu.boot(name, model, firmware, image, script)

        with ThreadPoolExecutor(len(jobs)) as pool:
            list(pool.map(boot, jobs))

    def same(self, a, b, name):
        return screen(WORK / a, name) == screen(WORK / b, name)

    def load(self, name):
        text = cat(self.disks[name], "RainbOS/load.txt")
        self.assertIsNotNone(text, f"no RainbOS/load.txt on the {name} disk\n{self.emu.logs[name]}")
        return text

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.emu.logs.items():
            self.assertIn("end of script", log, name)

    def test_the_5g_hides_search_without_the_extension(self):
        self.assertFalse(self.same("5g-stock", "5.5g-stock", "music.png"))
        self.assertTrue(self.same("5g-core", "5g-stock", "music.png"))

    def test_the_5g_shows_search_in_music_with_the_extension(self):
        load = self.load("5g-search")
        self.assertRegex(load, r"(?im)^load search\.rbx version 1\.0: API 1\.0, ")
        self.assertIn("search: Search shows in Music", load)
        self.assertTrue(self.same("5g-search", "5.5g-stock", "music.png"))

    def test_search_finds_songs_on_the_5g(self):
        for name in SCREENS[1:]:
            with self.subTest(screen=name):
                self.assertTrue(self.same("5g-search", "5.5g-stock", name))
        self.assertNotEqual(screen(WORK / "5g-search", "typed.png"), screen(WORK / "5g-search", "results.png"))

    def test_the_5_5g_is_unchanged(self):
        load = self.load("5.5g-search")
        self.assertIn("search: this player already shows Search; nothing changed", load)
        self.assertNotIn("refuse patch", load)
        for name in SCREENS:
            with self.subTest(screen=name):
                self.assertTrue(self.same("5.5g-search", "5.5g-stock", name))


if __name__ == "__main__":
    unittest.main()
