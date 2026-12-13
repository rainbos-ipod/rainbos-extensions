#!/usr/bin/env python3
"""End-to-end check of Long Names in rainbow-emu.

    python3 long-names/test_long_names.py

Builds the core, Long Names, Up Next and a firmware area with the core, and testlib disks with --long-names, whose
first artist, first album and that album's first two songs have names too wide for a row. Then it boots them in
rainbow-emu at once, on battery, and screenshots the list every 70 ms, half a step of the scroll:

- songs: opens Songs, whose first row, Aardvark Overture, is highlighted, and watches it for 9 s. Then moves the
  highlight down to Aardvark Reprise while the first is scrolling, back up to Aardvark Overture, and down to Anel,
  which fits.
- songs-control and songs-stock: the same with no extension on the disk, on the core and on Apple's firmware.
- artists, albums: opens Artists and highlights Aardvark and the Unreasonably Long Band Name, under All, and opens
  Albums and highlights Aardvark Anthology; with artists-stock and albums-stock on Apple's firmware.
- up-next: on a disk of 20 songs of 70 s with Up Next too, plays Elwyn, chooses Play Next on Aardvark Overture and
  opens Up Next, whose first row it is.
- twice: boots a disk with the extension and a probe that loads after it and replaces Albums' list twice, once
  naming a resource the lookup does not answer, which the core must refuse, and once on top of the extension's.

Needs what core/test_e2e.py needs, found the same way by core/paths.py. Everything it writes goes under
build/long-names-test.
"""

import shutil
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from firmware import CORE, ROOT  # noqa: E402
from paths import EMU, INSTALLER, STOCK, TESTLIB  # noqa: E402
from test_e2e import AREA_BYTES, png_pixels, run  # noqa: E402

WORK = ROOT / "build/long-names-test"
# A list row is 18 pixels high; the first starts under the title bar.
ROW_TOP, ROW_HEIGHT = 20, 18
SCREEN_ROWS = 128
# The text of a row, inside the highlight's left margin and left of the arrow and the scroll bar.
TEXT_COLUMNS = (10, 140)
FRAME_MS = 70
STEP_PX = 8
# The pauses: at the start, partway, which Songs' long title reaches at 128 px, and at the end.
START_MS, PART_MS, END_MS = 1250, 840, 1250

BOOT = "wait 10s\npress select\nwait 1s\nturn 4\nwait 300ms\n"
OPEN = "press select\nwait 2s\n"
BACK = "press menu\nwait 2s\n"
HOLD = "hold select 1500ms\nwait 1s\n"
DEAD = "turn 4\nwait 300ms\n"
TOP = "turn -100\nwait 1s\n"


def down(rows):
    return f"turn {5 * rows}\nwait 500ms\n"


def frames(name, ms):
    """A screenshot every FRAME_MS for ms."""
    return "".join(f"screenshot {name}-{i:03}.png\nwait {FRAME_MS}ms\n" for i in range(ms // FRAME_MS))


# Music's rows: Artists, Albums, Songs; and Songs' third row, Anel, the first that fits.
ARTISTS, ALBUMS, SONGS, ANEL = 1, 2, 3, 2
# Opening a list slides it in for about 350 ms; the frames start after.
SLIDE = "wait 500ms\n"
# Open Songs and watch its first row; at 9.5 s, while it scrolls again, move down a row and watch, then back up,
# then down to Anel.
SONGS_SCRIPT = (BOOT + OPEN + down(SONGS) + "press select\n" + SLIDE + frames("first", 9000)
                + "turn 5\n" + frames("second", 3000) + "turn -5\n" + frames("back", 1500)
                + f"turn {5 * ANEL}\n" + frames("short", 3000))
# Artists and Albums start with All; the second row is the long one.
ARTISTS_SCRIPT = BOOT + OPEN + down(ARTISTS) + OPEN + "turn 5\n" + frames("row", 9000)
ALBUMS_SCRIPT = BOOT + OPEN + down(ALBUMS) + OPEN + "turn 5\n" + frames("row", 9000)
# Songs on the 20-song disk: the two Aardvarks, then Elwyn. Play Elwyn, go back to Songs, hold Select on the first
# row and choose Play Next, then open Up Next, Music's last item.
ELWYN = 2
UP_NEXT_SCRIPT = (BOOT + OPEN + down(SONGS) + OPEN + down(ELWYN) + OPEN + "wait 10s\n" + BACK + TOP + HOLD + OPEN
                  + DEAD + BACK + "turn 200\nwait 1s\npress select\n" + SLIDE + frames("row", 9000))


def screen(png):
    """The LCD's rows of one of rainbow-emu's screenshots, without the rows it adds below."""
    return png_pixels(png)[:SCREEN_ROWS]


# Loads after Long Names, which replaced Albums' list, View 0x3302, with a copy of two records, 164 bytes.
PROBE = r"""
#include "rainbos.h"
extern rainbos_u32 apple_resource(rainbos_u32 type, int id);
static rainbos_u32 copy[41];
void rainbos_init(const struct rainbos_api *api)
{
    const rainbos_u32 *albums = (const rainbos_u32 *)apple_resource(0x56696577, 0x3302);
    for (int i = 0; i < 41; i++)
        copy[i] = albums[i];
    if (api->replace_resource(0x56696577, 0x3302, 0, copy) == -1)
        api->log("probe: a stale stock is refused");
    if (!api->replace_resource(0x56696577, 0x3302, albums, copy) && apple_resource(0x56696577, 0x3302) == (rainbos_u32)copy)
        api->log("probe: Albums answers the probe's copy of Long Names' copy");
}
"""


def band(png, row):
    """The pixels of a list row's text."""
    pixels = png_pixels(png)[ROW_TOP + ROW_HEIGHT * row:ROW_TOP + ROW_HEIGHT * (row + 1)]
    return [p[TEXT_COLUMNS[0]:TEXT_COLUMNS[1]] for p in pixels]


def shift(before, after):
    """How far left the text moved from before to after, or None if after is not before moved left. Compares the
    columns that stay inside the text in both, clear of the right edge, where a row with an arrow ends sooner."""
    width = TEXT_COLUMNS[1] - TEXT_COLUMNS[0] - 3 * STEP_PX - 16
    for d in range(0, 3 * STEP_PX):
        if all(a[d:d + width] == b[:width] for a, b in zip(before, after)):
            return d
    return None


def torn(before, during, after):
    """Whether a frame caught the LCD partway through drawing the row: its columns left of some column are the next
    frame's and the rest the frame before's. How the frames fall against the drawing differs between disks."""
    if during in (before, after) or shift(before, during) is not None or shift(before, after) is None:
        return False
    return any(all(d == a[:c] + b[c:] for b, d, a in zip(before, during, after)) for c in range(1, len(during[0])))


def stages(bands):
    """The row's text over time as [offset in px, first frame, frames held], with each change a shift left from the
    one before, or a jump back to the first frame's text, offset 0. None stands for a change that is neither. A
    frame caught partway through drawing counts as the frame before it."""
    out = [[0, 0, 1]]
    last = bands[0]
    for i in range(1, len(bands)):
        if bands[i] == last or (i + 1 < len(bands) and torn(last, bands[i], bands[i + 1])):
            out[-1][2] += 1
            continue
        if bands[i] == bands[0]:
            out.append([0, i, 1])
        else:
            d = shift(last, bands[i])
            out.append([None if d is None or out[-1][0] is None else out[-1][0] + d, i, 1])
        last = bands[i]
    return out


class LongNamesInEmulator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for p in (STOCK, EMU, INSTALLER, TESTLIB):
            if not p.exists():
                raise unittest.SkipTest(f"{p} is missing; see core/test_e2e.py")
        WORK.mkdir(parents=True, exist_ok=True)
        run(sys.executable, CORE / "build.py", "--stock", STOCK, "--out", WORK / "core")
        probe = WORK / "resource-probe"
        shutil.rmtree(probe, ignore_errors=True)
        probe.mkdir()
        (probe / "probe.c").write_text(PROBE)
        (probe / "extension.json").write_text('{"name": "resource-probe", "sources": ["probe.c"], "hooks": []}')
        for ext in (HERE, HERE.parent / "up-next", probe):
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

        def add(*names):
            return [a for n in names for a in ("--add", f"RainbOS/ext/{n}.rbx={WORK / n}.rbx")]

        disks = {"long": ["--tracks", 100, *add("long-names")], "plain": ["--tracks", 100],
                 "queue": ["--tracks", 20, "--audio", "--seconds", 70, *add("long-names", "up-next")],
                 "twice": ["--tracks", 100, *add("long-names", "resource-probe")]}
        for disk, args in disks.items():
            run(TESTLIB, *args, "--long-names", "--out", WORK / f"disk-{disk}.img")

        def start(name, script, disk, firmware):
            (WORK / f"{name}.txt").write_text(script)
            out = WORK / name
            shutil.rmtree(out, ignore_errors=True)
            (WORK / f"{name}.img").unlink(missing_ok=True)
            out.mkdir()
            return subprocess.Popen(
                [str(EMU), "--firmware", str(firmware), "--disk", str(WORK / f"disk-{disk}.img"), "--board",
                 "0x50013", "--quiet", "--power", "battery", "--script", str(WORK / f"{name}.txt"), "--out", str(out),
                 "--save-disk", str(WORK / f"{name}.img")],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

        runs = {"songs": (SONGS_SCRIPT, "long", area), "songs-control": (SONGS_SCRIPT, "plain", area),
                "songs-stock": (SONGS_SCRIPT, "plain", STOCK), "artists": (ARTISTS_SCRIPT, "long", area),
                "artists-stock": (ARTISTS_SCRIPT, "plain", STOCK), "albums": (ALBUMS_SCRIPT, "long", area),
                "albums-stock": (ALBUMS_SCRIPT, "plain", STOCK), "up-next": (UP_NEXT_SCRIPT, "queue", area),
                "twice": (BOOT, "twice", area)}
        procs = {name: start(name, *args) for name, args in runs.items()}
        cls.logs, cls.loads = {}, {}
        for name, p in procs.items():
            output = p.communicate()[0]
            log = WORK / name / "run.log"
            cls.logs[name] = output + (log.read_text() if log.exists() else "")
            r = subprocess.run([str(TESTLIB), "cat", str(WORK / f"{name}.img"), "RainbOS/load.txt"],
                               capture_output=True, text=True)
            cls.loads[name] = r.stdout if r.returncode == 0 else None

    def shots(self, name, prefix):
        return sorted((WORK / name).glob(f"{prefix}-*.png"))

    def bands(self, name, prefix, row):
        return [band(p.read_bytes(), row) for p in self.shots(name, prefix)]

    def others(self, name, prefix, row):
        """Each frame's pixels outside the row: the title bar and every other row."""
        rows = [y for y in range(SCREEN_ROWS) if not ROW_TOP + ROW_HEIGHT * row <= y < ROW_TOP + ROW_HEIGHT * (row + 1)]
        return [[screen(p.read_bytes())[y] for y in rows] for p in self.shots(name, prefix)]

    def assert_scrolls_and_returns(self, name, prefix, row):
        """The row holds still at its start for the start pause, moves left a step at a time with a pause partway
        after each 90% of its width, holds with its end showing for the end pause and then shows its start again,
        for the start pause. Returns the stages."""
        s = stages(self.bands(name, prefix, row))
        self.assertNotIn(None, [offset for offset, _, _ in s], s)
        ms = [(offset, held * FRAME_MS) for offset, _, held in s]
        self.assertEqual(ms[0][0], 0)
        # Frames start up to 0.5 s into the start pause.
        self.assertGreaterEqual(ms[0][1], START_MS - 500 - FRAME_MS)
        back = next(i for i in range(1, len(ms)) if ms[i][0] == 0)
        moving = ms[1:back]
        # Each step is 8 px, but the last, which stops at the end.
        self.assertEqual({b[0] - a[0] for a, b in zip(ms, moving[:-1])}, {STEP_PX}, s)
        self.assertIn(moving[-1][0] - moving[-2][0], range(1, STEP_PX + 1), s)
        # A step shows for 140 ms, give or take a frame.
        for _, held in moving[:-1]:
            if held > 4 * FRAME_MS:
                self.assertAlmostEqual(held, PART_MS, delta=2 * FRAME_MS)
        self.assertAlmostEqual(moving[-1][1], END_MS, delta=2 * FRAME_MS)
        if back + 1 < len(ms):
            self.assertAlmostEqual(ms[back][1], START_MS, delta=2 * FRAME_MS)
        return s

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_the_extension_logs_the_lists_it_changed(self):
        self.assertIn("long-names: the highlighted row scrolls a long name in Songs, Albums, Composers, Artists, "
                      "Genres, an album's songs and a playlist's songs", self.loads["songs"])
        self.assertNotIn("refuse", self.loads["songs"])
        self.assertNotIn("long-names", self.loads["songs-control"] or "")

    def test_the_core_checks_what_a_resource_replaces_and_applies_a_later_one_on_top(self):
        load = self.loads["twice"]
        self.assertIn("long-names: the highlighted row scrolls a long name", load)
        self.assertRegex(load, r"(?m)^refuse resource 0x56696577 0x3302: the lookup answers 0x1[0-9a-f]{7}, not 0x0$")
        self.assertIn("probe: a stale stock is refused", load)
        self.assertIn("probe: Albums answers the probe's copy of Long Names' copy", load)

    def test_a_long_title_in_songs_pauses_scrolls_pauses_at_its_end_and_returns(self):
        s = self.assert_scrolls_and_returns("songs", "first", 0)
        self.assertIn(PART_MS // FRAME_MS, [held for _, _, held in s[1:-2]], s)
        # Each stage, for the record.
        print("\nsongs:", [(offset, first * FRAME_MS, held * FRAME_MS) for offset, first, held in s])

    def test_rows_not_highlighted_look_as_on_stock_while_it_scrolls(self):
        self.assertEqual(self.others("songs", "first", 0), self.others("songs-stock", "first", 0))
        self.assertNotEqual(self.bands("songs", "first", 0)[0], self.bands("songs-stock", "first", 0)[0])

    def test_moving_the_highlight_starts_the_new_row_from_its_beginning(self):
        second = stages(self.bands("songs", "second", 1))
        self.assertEqual(second[0][0], 0)
        self.assertAlmostEqual(second[0][2] * FRAME_MS, START_MS, delta=2 * FRAME_MS)
        self.assertEqual(second[1][0], STEP_PX)
        # The row left behind is drawn as Apple draws it, as is every other.
        self.assertEqual(self.others("songs", "second", 1), self.others("songs-stock", "second", 1))
        back = self.bands("songs", "back", 0)
        self.assertEqual(back[0], self.bands("songs", "first", 0)[0])
        self.assertAlmostEqual(stages(back)[0][2] * FRAME_MS, START_MS, delta=2 * FRAME_MS)

    def test_a_short_title_looks_as_on_stock(self):
        shots = [p.read_bytes() for p in self.shots("songs", "short")]
        stock = [p.read_bytes() for p in self.shots("songs-stock", "short")]
        self.assertEqual([screen(p)[ROW_TOP:] for p in shots], [screen(p)[ROW_TOP:] for p in stock])

    def test_artists_albums_and_up_next_scroll_the_same(self):
        for name, row in (("artists", 1), ("albums", 1), ("up-next", 0)):
            with self.subTest(name):
                self.assert_scrolls_and_returns(name, "row", row)
        for name, row in (("artists", 1), ("albums", 1)):
            with self.subTest(name):
                self.assertEqual(self.others(name, "row", row), self.others(f"{name}-stock", "row", row))

    def test_without_the_extension_the_screens_match_stock(self):
        for prefix in ("first", "second", "back", "short"):
            with self.subTest(prefix):
                control = [p.read_bytes() for p in self.shots("songs-control", prefix)]
                stock = [p.read_bytes() for p in self.shots("songs-stock", prefix)]
                self.assertTrue(control)
                self.assertEqual([screen(p) for p in control], [screen(p) for p in stock])


if __name__ == "__main__":
    unittest.main(verbosity=2)
