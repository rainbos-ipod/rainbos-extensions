#!/usr/bin/env python3
"""End-to-end check of Album Mix on the 4G Color, in rainbow-emu --model color.

    python3 album-mix/test_album_mix_color.py

The 4G Color's suite: test_album_mix.py is the 4G mono's and the mini 2G's. It builds rainbos-color's core and Album
Mix for the Color, the area with rainbos-color's core/area.py, and a 40-track testlib library with audio, four albums
of 8, 10, 10 and 12 tracks, with the extension and its file, RainbOS/albummix.set, On or Off. It runs:

- settings: opens Settings, goes down to Album Mix after Shuffle, screenshots it, chooses it and screenshots it
  again. again: the next boot of the disk that run saved, screenshotting the row.
- With the play lists read over GDB, as rainbos-color's core/test_shuffle.py reads them (ticket 0235): each run sets
  Settings > Shuffle to Songs or Albums, goes back to the main menu and starts Shuffle Songs, and as Select comes up
  the test sets the random state to 0x1e3779b1, stops at the album shuffle 0x44f6c to read the list it starts from
  and after its call at 0xf406c to read the list it built.
  - mix: Albums with Album Mix On. hidden: the same on the core with no extension and Apple's hidden flag, the
    settings' +0x93, set as the shuffle reads it. Album Mix plays what the hidden mode plays: every album together,
    its songs shuffled, every song once.
  - albums: Albums with Album Mix Off, and albums-stock on Apple's firmware: each album whole and in order, as stock.
  - songs: Songs with Album Mix On, and songs-stock on Apple's firmware: Album Mix leaves Shuffle Songs alone.

Needs rainbos-color (RAINBOS_COLOR_FIRMWARE, else beside this repository), Apple's Firmware-11.4.2.1, rainbow-emu
and testlib, found as rainbos-color's core/test_e2e.py finds them. Everything it writes goes under
build/album-mix-color. It skips when RAINBOS_MODEL names another model.
"""

import json
import os
import shutil
import struct
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# Another model named by RAINBOS_MODEL, as regress.py runs every suite for one model, skips this one.
ASKED = os.environ.get("RAINBOS_MODEL", "ipod-4g-color")
os.environ["RAINBOS_MODEL"] = "ipod-4g-color"
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from firmware import BUILD_EXT, ROOT  # noqa: E402
from paths import EMU, STOCK, TESTLIB  # noqa: E402
from test_crash import free_port  # noqa: E402
from test_e2e import build_area_file, run, screen_rows  # noqa: E402
from test_shuffle import (BUILT_AT, FLAGS_AT, HIDDEN_FLAG, NAVIGATE, SHUFFLE_TIMEOUT, SOURCE_AT, STATE,  # noqa: E402
                          Probe, albums, runs_of)
import emu_model  # noqa: E402

WORK = ROOT / "build/album-mix-color"
TRACKS = 40
# The file: "RBS1", the value and its complement.
MAGIC = 0x31534252
# Choose English, then Settings, the main menu's fourth row, and go down past About, Main Menu and Shuffle to Album
# Mix, Settings' fourth row.
TO_ALBUM_MIX = "wait 12s\npress select\nwait 1s\nturn 19\nwait 300ms\npress select\nwait 1s\nturn 19\nwait 500ms\n"
SETTINGS = TO_ALBUM_MIX + "screenshot off.png\npress select\nwait 1s\nscreenshot on.png\nwait 2s\n"
AGAIN = TO_ALBUM_MIX + "screenshot again.png\n"
# Below the title bar, whose battery icon and clock can change between runs.
BODY = range(22, emu_model.SCREEN.stop)
# Settings from About to Repeat, Album Mix highlighted after Shuffle, with Off and then On on its right. SHA-256 of
# the screens below the title bar, recorded from runs whose screenshots were checked by eye.
ALBUM_MIX_OFF_SCREEN = "0b1cf67d14533b9cc42eaa56ae73bdb054225dd2d70ba9674b9e297f5e913c55"
ALBUM_MIX_ON_SCREEN = "d91c7861c112e5864b1266effa9706b0943b35f120b3e1858590ca25bc41c2c1"
# Each play-list run: its firmware, its disk, how many times it presses Select on Shuffle (1 Songs, 2 Albums), and
# whether it sets the hidden flag.
SHUFFLES = {"mix": ("core", "set1", 2, False), "hidden": ("core", "plain", 2, True),
            "albums": ("core", "set0", 2, False), "albums-stock": ("stock", "plain", 2, False),
            "songs": ("core", "set1", 1, False), "songs-stock": ("stock", "plain", 1, False)}


def shuffle(firmware, disk, selects, hidden, out):
    """Boots firmware on disk, sets Shuffle and starts Shuffle Songs; returns the list the album shuffle started from
    and the list it built, as track IDs."""
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()
    port = free_port()
    script = NAVIGATE.format(selects="press select\nwait 500ms\n" * selects).replace("GDB", f"gdb {port}")
    (out / "script.txt").write_text(script)
    p = subprocess.Popen([str(EMU), *emu_model.EMU_ARGS, "--firmware", str(firmware), "--disk", str(disk), "--quiet",
                          "--power", "battery", "--script", str(out / "script.txt"), "--out", str(out)],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    stops = (SOURCE_AT, BUILT_AT) + ((FLAGS_AT,) if hidden else ())
    source = built = None
    try:
        gdb = Probe(port, p)
        gdb.write(*STATE)
        for at in stops:
            gdb.breakpoint(at)
        deadline = time.monotonic() + SHUFFLE_TIMEOUT
        while built is None:
            gdb.wait_stop(max(1, deadline - time.monotonic()))
            r = gdb.registers()
            pc = r[15] & 0x0FFFFFFF
            if pc == FLAGS_AT:
                gdb.write(r[0] + HIDDEN_FLAG, b"\1")
            elif pc == SOURCE_AT and source is None:
                source = gdb.tracks(r[4])
            elif pc == BUILT_AT and source is not None:
                built = gdb.tracks(r[0]) if r[0] else []
        for at in stops:
            gdb.breakpoint(at, False)
        gdb.detach()
    except BaseException:
        p.kill()
        raise
    finally:
        (out / "emu.log").write_text(p.communicate()[0])
    (out / "lists.json").write_text(json.dumps({"source": source, "built": built}))
    return source, built


class AlbumMixOnTheColor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if ASKED != "ipod-4g-color":
            raise unittest.SkipTest(f"a 4G Color suite; RAINBOS_MODEL is {ASKED}")
        for p in emu_model.NEEDS:
            if not p.exists():
                raise unittest.SkipTest(f"{p} is missing; see rainbos-color's core/test_e2e.py")
        WORK.mkdir(parents=True, exist_ok=True)
        firmware = {"core": emu_model.build_area(WORK), "stock": WORK / "stock-area.bin"}
        build_area_file(None, firmware["stock"])
        run(sys.executable, *BUILD_EXT, "--stock", STOCK, "--out", WORK, HERE)
        ext = ("--add", f"RainbOS/ext/album-mix.rbx={WORK / 'album-mix.rbx'}")
        library = ("--tracks", TRACKS, "--audio")
        run(TESTLIB, *library, *ext, "--db", WORK / "iTunesDB", "--out", WORK / "ext.img")
        for value in (0, 1):
            (WORK / f"albummix{value}.set").write_bytes(struct.pack("<III", MAGIC, value, value ^ 0xFFFFFFFF))
            run(TESTLIB, *library, *ext, "--add", f"RainbOS/albummix.set={WORK / f'albummix{value}.set'}",
                "--out", WORK / f"set{value}.img")
        run(TESTLIB, *library, "--out", WORK / "plain.img")
        cls.album_names = albums((WORK / "iTunesDB").read_bytes())

        def emulate(name, script, disk):
            (WORK / f"{name}.txt").write_text(script)
            out = WORK / name
            shutil.rmtree(out, ignore_errors=True)
            (WORK / f"{name}.img").unlink(missing_ok=True)
            out.mkdir()
            p = subprocess.run([str(EMU), *emu_model.EMU_ARGS, "--firmware", str(firmware["core"]), "--disk",
                                str(disk), "--quiet", "--power", "battery", "--script", str(WORK / f"{name}.txt"),
                                "--out", str(out), "--save-disk", str(WORK / f"{name}.img")],
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            log = out / "run.log"
            return name, p.stdout + (log.read_text() if log.exists() else "")

        def settings():
            logs = dict([emulate("settings", SETTINGS, WORK / "ext.img")])
            logs.update([emulate("again", AGAIN, WORK / "settings.img")])
            return logs

        def lists(name):
            fw, disk, selects, hidden = SHUFFLES[name]
            return name, shuffle(firmware[fw], WORK / f"{disk}.img", selects, hidden, WORK / name)

        with ThreadPoolExecutor(4) as pool:
            done = pool.submit(settings)
            cls.lists = dict(pool.map(lists, SHUFFLES))
            cls.logs = done.result()
        cls.loads = {}
        for name in ("settings", "again"):
            r = subprocess.run([str(TESTLIB), "cat", str(WORK / f"{name}.img"), "RainbOS/load.txt"],
                               capture_output=True, text=True)
            cls.loads[name] = r.stdout if r.returncode == 0 else ""
        r = subprocess.run([str(TESTLIB), "cat", str(WORK / "settings.img"), "RainbOS/albummix.set"],
                           capture_output=True)
        cls.saved = r.stdout if r.returncode == 0 else None

    def album(self, source):
        """Maps a track ID to its album. The source list holds every track once, and the IDs are the database's
        order from the lowest."""
        base = min(source)
        return lambda x: self.album_names[x - base] if 0 <= x - base < TRACKS else None

    def order(self, name):
        source, built = self.lists[name]
        self.assertIsNotNone(built, f"no play list for {name}; see {WORK / name / 'emu.log'}")
        self.assertEqual(sorted(source), list(range(min(source), min(source) + TRACKS)), name)
        return source, built

    def screen(self, name, shot):
        return screen_rows((WORK / name / shot).read_bytes(), BODY)

    def test_settings_runs_finish_their_scripts(self):
        for name in ("settings", "again"):
            self.assertIn("end of script", self.logs[name], name)

    def test_the_extension_loads_and_adds_its_row(self):
        self.assertIn("load album-mix.rbx", self.loads["settings"])
        self.assertNotIn("refuse", self.loads["settings"])
        self.assertIn("album-mix: Album Mix after Shuffle, Off", self.loads["settings"])
        self.assertIn("album-mix: Album Mix after Shuffle, On", self.loads["again"])

    def test_album_mix_shows_its_value_in_settings_and_keeps_it_over_a_restart(self):
        off, on, again = (self.screen("settings", "off.png"), self.screen("settings", "on.png"),
                          self.screen("again", "again.png"))
        self.assertNotEqual(off, on)
        self.assertEqual(again, on)
        self.assertEqual(off, ALBUM_MIX_OFF_SCREEN)
        self.assertEqual(on, ALBUM_MIX_ON_SCREEN)
        self.assertEqual(self.saved, struct.pack("<III", MAGIC, 1, 0xFFFFFFFE))

    def test_album_mix_plays_each_album_together_with_its_songs_shuffled_and_none_repeated_or_missing(self):
        source, built = self.order("mix")
        album = self.album(source)
        self.assertEqual(sorted(built), sorted(source), "a song repeated or missing")
        self.assertEqual(sorted(runs_of(built, album)), sorted(set(self.album_names)), "an album split")
        self.assertTrue(any([x for x in built if album(x) == a] != [x for x in source if album(x) == a]
                            for a in set(self.album_names)), "no album's songs shuffled")

    def test_album_mix_plays_what_the_hidden_mode_plays(self):
        self.assertEqual(self.order("mix"), self.order("hidden"))

    def test_shuffle_albums_with_album_mix_off_plays_as_stock_does_each_album_whole_and_in_order(self):
        source, built = self.order("albums")
        self.assertEqual((source, built), self.order("albums-stock"))
        album = self.album(source)
        self.assertEqual(sorted(runs_of(built, album)), sorted(set(self.album_names)))
        for a in set(self.album_names):
            self.assertEqual([x for x in built if album(x) == a], [x for x in source if album(x) == a], a)

    def test_shuffle_songs_with_album_mix_on_plays_as_stock_does(self):
        source, built = self.order("songs")
        self.assertEqual((source, built), self.order("songs-stock"))
        self.assertEqual(sorted(built), sorted(source))
        self.assertGreater(len(runs_of(built, self.album(source))), len(set(self.album_names)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
