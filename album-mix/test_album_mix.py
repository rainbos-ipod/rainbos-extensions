#!/usr/bin/env python3
"""End-to-end check of Album Mix and the core's shuffle fixes in rainbow-emu.

    python3 album-mix/test_album_mix.py

Builds the core, the extension and a firmware area with the core through the installer's command line. On a
40-track testlib library with audio and the extension (four albums: 8, 10, 10 and 12 tracks), it runs:

- settings: rainbow-emu opens Settings, goes down to Album Mix, screenshots it, chooses it and screenshots it
  again. again: the next boot of the disk that run saved, screenshotting the row.
- With ticket 0047's play-list probe, shufprobe, which logs the list the shuffle starts from and the list it
  builds: Shuffle set to Songs, then to Albums, each on the stock firmware and on the core with the extension;
  Albums with Album Mix on; and Songs on the core with the seed forced to 0. Each sets the random state to
  0x1e3779b1 after the presses, as 0047's runs do; with that state, the unfixed mix loses 8 of the 40 tracks.

Needs what core/test_e2e.py needs, found the same way by core/paths.py, and shufprobe: build it as
research/0047-album-shuffle/README.md says, or name it with RAINBOW_SHUFPROBE. Everything it writes goes under
build/album-mix.

RAINBOS_MODEL=ipod-mini-2g runs it on the mini 2G (firmware.py), with rainbos-mini's copy of shufprobe, which takes
--model: build it as rainbos-mini's research/0231-album-mix/README.md says. Its mix and seed0 runs need the core's
shuffle fixes, which come to the mini with ticket 0229. For any other model it skips: the 4G Color's suite is
test_album_mix_color.py and the Video's test_album_mix_video.py.
"""

import os
import shutil
import struct
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from firmware import BUILD_EXT, FIRMWARE, MODEL, ROOT  # noqa: E402
from paths import EMU, STOCK, TESTLIB  # noqa: E402
from test_e2e import run, screen_rows  # noqa: E402
from emu_model import EMU_ARGS, FOUR_G, NEEDS, SCREEN, build_area  # noqa: E402

WORK = ROOT / "build/album-mix"
PROBE_DIR = "0047-album-shuffle" if FOUR_G else "0231-album-mix"
SHUFPROBE = Path(os.environ.get("RAINBOW_SHUFPROBE", FIRMWARE / f"research/{PROBE_DIR}/probe/target/release/shufprobe"))
TRACKS = 40

# Choose English, then Settings, then go down three rows past About, Main Menu and Shuffle to Album Mix.
TO_ALBUM_MIX = "wait 12s\npress select\nwait 1s\nturn 14\nwait 300ms\npress select\nwait 1s\nturn 15\nwait 500ms\n"
SETTINGS = TO_ALBUM_MIX + "screenshot off.png\npress select\nwait 1s\nscreenshot on.png\nwait 2s\n"
AGAIN = TO_ALBUM_MIX + "screenshot again.png\n"
# Settings from About to Backlight Timer (to Repeat on the mini 2G), Album Mix highlighted after Shuffle, with Off and
# then On on its right. SHA-256 of the screens, recorded from runs whose screenshots were checked by eye.
SCREENS = {
    "ipod-4g-mono": ("ee45c901afa577ee4c4db731c95cd9656153eac041f5e54f98cbcb9f19d51e0e",
                     "0d9baecc09924b38d354f5f47590e746a3a6f702b7f18d401c69510eef7071b5"),
    "ipod-mini-2g": ("a6d86f1a8816c665a71d4ea5b6d783cf17f9fa4a6a39f0affec16206fd485b23",
                     "9f158df4496e5cf7edcfafb9440dd9dca3a72b61d002317ec0418a3ba4b776c3"),
}
# The other models have suites of their own, which skip for any model but theirs.
OTHER_SUITES = {"ipod-4g-color": "test_album_mix_color.py", "ipod-video-5g": "test_album_mix_video.py",
                "ipod-video-5-5g": "test_album_mix_video.py"}
ALBUM_MIX_OFF_SCREEN, ALBUM_MIX_ON_SCREEN = SCREENS.get(MODEL, (None, None))

# shufprobe steps, as research/0047-album-shuffle/run.sh: choose English and Settings, go down to Shuffle and press
# Select `shuffle` times (1 Songs, 2 Albums), optionally go down to Album Mix and choose it, set the random state,
# go back to the main menu and start Shuffle Songs.
# On the 4G mono the random state is at 0x10419d90, the seed read at 0x72890, and the list the shuffle starts from is
# r4 at 0x4b62c and the list it built r0 at 0xd0b3c. On the mini 2G they are 0x104198a8, 0x5d0, 0x4a108 and 0xc99ec,
# as rainbos-mini's core/test_shuffle.py (ticket 0229) has them.
STATE_AT, SEED_AT, SOURCE_AT, PLAYED_AT = {"ipod-4g-mono": (0x10419D90, 0x72890, 0x4B62C, 0xD0B3C),
                                           "ipod-mini-2g": (0x104198A8, 0x5D0, 0x4A108, 0xC99EC)}.get(MODEL, (0,) * 4)
STATE = f"--do poke:{STATE_AT:#x}:b179371e01000000"  # 0x1e3779b1, and the stock seeded flag
# The seed read answers 0: mov r0, #0; mov pc, lr.
SEED_ZERO = f"--do poke:{0x10000000 + SEED_AT:#x}:0000a0e30ef0a0e1"
PROBES = (f"--max 400 --break {SOURCE_AT:#x} --list {SOURCE_AT:#x}:r4:5 --break {PLAYED_AT:#x} "
          f"--list {PLAYED_AT:#x}:r0:5" + ("" if FOUR_G else " " + " ".join(EMU_ARGS)))


def steps(shuffle, mix=False, state=True):
    s = ("--do wait:10000 --do press:select --do wait:1000 --do turn:14 --do press:select --do wait:1000 "
         "--do turn:10 --do wait:500 " + "--do press:select " * shuffle)
    if mix:
        s += "--do turn:5 --do press:select "
    if state:
        s += STATE + " "
    return s + "--do press:menu --do wait:500 --do turn:9 --do arm --do press:select --do wait:3000"


def lists(text):
    """The play lists a shufprobe log holds, as lists of track item IDs (each item's word at +0x10)."""
    out, cur = [], None
    for line in text.splitlines():
        if line.startswith("  list"):
            cur = []
            out.append(cur)
        elif line.startswith("  item") and cur is not None:
            cur.append(int(line.split()[7], 16))
    return out


def albums(db):
    """Each track's album, kind 3, in the database's order."""
    def u32(at):
        return struct.unpack_from("<I", db, at)[0]
    out, at = [], 0
    while (at := db.find(b"mhit", at)) >= 0:
        header, length, count = u32(at + 4), u32(at + 8), u32(at + 12)
        q = at + header
        for _ in range(count):
            if u32(q + 12) == 3:
                out.append(db[q + 40:q + 40 + u32(q + 28)].decode("utf-16-le"))
            q += u32(q + 8)
        at += length
    return out


def runs_of(seq, album):
    """The album of each run of consecutive tracks from one album, in play order."""
    out = []
    for x in seq:
        if not out or out[-1] != album(x):
            out.append(album(x))
    return out


class AlbumMixInEmulator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if MODEL not in SCREENS:
            raise unittest.SkipTest(f"{MODEL}'s suite is album-mix/{OTHER_SUITES.get(MODEL, 'none')}")
        for p in (*NEEDS, SHUFPROBE):
            if not p.exists():
                raise unittest.SkipTest(f"{p} is missing; see the docstring")
        WORK.mkdir(parents=True, exist_ok=True)
        area = build_area(WORK)
        run(sys.executable, *BUILD_EXT, "--stock", STOCK, "--out", WORK, HERE)
        disk = WORK / "lib40.img"
        run(TESTLIB, "--tracks", TRACKS, "--audio", "--db", WORK / "iTunesDB",
            "--add", f"RainbOS/ext/album-mix.rbx={WORK / 'album-mix.rbx'}", "--out", disk)
        cls.album_names = albums((WORK / "iTunesDB").read_bytes())

        def emulate(name, script, d):
            (WORK / f"{name}.txt").write_text(script)
            out = WORK / name
            shutil.rmtree(out, ignore_errors=True)
            (WORK / f"{name}.img").unlink(missing_ok=True)
            out.mkdir()
            return subprocess.Popen(
                [str(EMU), *EMU_ARGS, "--firmware", str(area), "--disk", str(d), "--quiet",
                 "--power", "battery", "--script", str(WORK / f"{name}.txt"), "--out", str(out),
                 "--save-disk", str(WORK / f"{name}.img")],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

        def probe(firmware, before, how):
            return subprocess.Popen([str(SHUFPROBE), "--firmware", str(firmware), "--disk", str(disk),
                                     *PROBES.split(), *before.split(), *how.split()],
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

        probes = {
            "songs-stock": probe(STOCK, "", steps(1)), "songs": probe(area, "", steps(1)),
            "albums-stock": probe(STOCK, "", steps(2)), "albums": probe(area, "", steps(2)),
            "mix": probe(area, "", steps(2, mix=True)),
            "seed0": probe(area, SEED_ZERO, steps(1, state=False)),
        }
        settings = emulate("settings", SETTINGS, disk)
        cls.logs = {"settings": settings.communicate()[0]}
        again = emulate("again", AGAIN, WORK / "settings.img")
        cls.logs["again"] = again.communicate()[0]
        for name in ("settings", "again"):
            log = WORK / name / "run.log"
            cls.logs[name] += log.read_text() if log.exists() else ""
        cls.lists = {}
        for name, p in probes.items():
            text = p.communicate()[0]
            (WORK / f"{name}.log").write_text(text)
            ls = lists(text)
            cls.lists[name] = (ls[0], ls[-1]) if len(ls) >= 2 else (None, None)

    def album(self, source):
        """Maps a track item ID to its album. The source list holds every track once, and the firmware's item IDs
        are the database's order from the lowest."""
        base = min(source)
        return lambda x: self.album_names[x - base] if 0 <= x - base < TRACKS else None

    def order(self, name):
        source, played = self.lists[name]
        self.assertIsNotNone(played, f"shufprobe logged no play list for {name}; see {WORK / (name + '.log')}")
        self.assertEqual(sorted(source), list(range(min(source), min(source) + TRACKS)))
        return source, played

    def screen(self, name, shot):
        return screen_rows((WORK / name / shot).read_bytes(), SCREEN)

    def test_settings_runs_finish_their_scripts(self):
        for name in ("settings", "again"):
            self.assertIn("end of script", self.logs[name], name)

    def test_album_mix_shows_its_value_in_settings_and_keeps_it_over_a_restart(self):
        off, on, again = (self.screen("settings", "off.png"), self.screen("settings", "on.png"),
                          self.screen("again", "again.png"))
        self.assertNotEqual(off, on)
        self.assertEqual(again, on)
        self.assertEqual(off, ALBUM_MIX_OFF_SCREEN)
        self.assertEqual(on, ALBUM_MIX_ON_SCREEN)

    def test_album_mix_plays_each_album_together_with_its_songs_shuffled_and_none_repeated_or_missing(self):
        source, played = self.order("mix")
        album = self.album(source)
        self.assertEqual(sorted(played), sorted(source), "a song repeated or missing")
        self.assertEqual(sorted(runs_of(played, album)), sorted(set(self.album_names)), "an album split")
        self.assertTrue(any([x for x in played if album(x) == a] != [x for x in source if album(x) == a]
                            for a in set(self.album_names)), "no album's songs shuffled")

    def test_a_seed_of_zero_still_shuffles_every_song_once(self):
        source, played = self.order("seed0")
        self.assertEqual(sorted(played), sorted(source), "a song repeated or missing")
        self.assertNotEqual(played, source)

    def test_shuffle_songs_plays_as_stock_does(self):
        source, played = self.order("songs")
        self.assertEqual((source, played), self.order("songs-stock"))
        self.assertEqual(sorted(played), sorted(source))
        self.assertGreater(len(runs_of(played, self.album(source))), len(set(self.album_names)))

    def test_shuffle_albums_with_album_mix_off_plays_as_stock_does_each_album_whole_and_in_order(self):
        source, played = self.order("albums")
        self.assertEqual((source, played), self.order("albums-stock"))
        album = self.album(source)
        self.assertEqual(sorted(runs_of(played, album)), sorted(set(self.album_names)))
        for a in set(self.album_names):
            self.assertEqual([x for x in played if album(x) == a], [x for x in source if album(x) == a], a)


if __name__ == "__main__":
    unittest.main(verbosity=2)
