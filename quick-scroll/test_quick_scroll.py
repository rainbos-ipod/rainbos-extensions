#!/usr/bin/env python3
"""End-to-end check of the Quick Scroll extension in rainbow-emu.

    python3 quick-scroll/test_quick_scroll.py

Builds the core, Quick Scroll, Album Artists and the test's probe extension in probe/, and boots runs in rainbow-emu at
once:

- songs, artists, album-artists, albums, genres, composers: a 2,000-track testlib disk whose names oddnames.py has
  given leading punctuation, digits and "The ", and 40 genres. Each opens its list, nudges it one row slowly, spins
  the wheel fast into letter mode, then steps back a letter at a time past the top and on a letter at a time past the end, stops, and nudges it slowly again. The
  probe writes each list's rows, in the list's own order, to the disk, and the highlighted row, its text, the text of
  the row above and how far the list has scrolled to fast RAM after every wheel event; the test reads them with
  probes and takes a screenshot after every step.
- extension-list: the same disk; the probe's own list of 40 rows, which the core shows on Artists' screen, spun fast.
- entry: the same disk's Genres, whose letters change every few rows. A sustained spin of one-position events every
  10 ms, a half-second flick of four-position events every 10 ms and a sustained spin of four-position events every
  16 ms, each from the top and
  stopped, with a screenshot every 100 ms to time letter mode coming on. In letter mode it then turns a full turn in
  one-position events, logging the row at every wheel event, and then turns 16 positions in one event.
- quick, stock, bare: a 100-track disk, with Quick Scroll on the core, on Apple's firmware, and on the core alone.
  Each scrolls Songs slowly and spins Artists, eight rows, fast; bare and stock also spin Songs fast.
- big-quick, big-bare, big-stock: a 20,000-track disk, with Quick Scroll, on the core alone and on Apple's firmware.
  Each opens Songs; big-quick and big-bare then spin and step on, big-quick through every letter.

Needs what core/test_e2e.py needs, found the same way by core/paths.py, and a rainbow-emu whose `turn` takes the
positions to a wheel event. Everything it writes goes under build/quick-scroll-test. RAINBOS_MODEL=ipod-mini-2g runs
it on the mini 2G (firmware.py), with 1.4.1's addresses and the mini's five rows.
"""

import re
import shutil
import subprocess
import sys
import unicodedata
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from firmware import BUILD_EXT, MODEL, ROOT  # noqa: E402
sys.path.insert(0, str(HERE))
import build_ext  # noqa: E402
import oddnames  # noqa: E402
from paths import EMU, STOCK, TESTLIB  # noqa: E402
from test_e2e import png_pixels, run, screen_rows  # noqa: E402
from emu_model import EMU_ARGS, NEEDS, build_area  # noqa: E402

WORK = ROOT / "build/quick-scroll-test"
PROBE = HERE / "probe"
# Each model's addresses and screen. On the 4G mono: the end of Apple's list wheel handler 0x86670, where the probe
# reads the list (mov r0, #1); the handler's entry, where a probe-at reads the row the last wheel event left; Apple's
# Songs row text, called once for each row the list draws; the instruction the extension's hook takes; the place
# where the import frees its scratch block, which a 20,000-track boot runs until; and the probe's mailbox in fast
# RAM, apple_fast_spare. Below the title bar, whose battery icon moves, the list shows six rows of 18 pixels, from
# screen row 20, in 150 columns beside the scroll bar. The mini 2G's are 1.4.1's same instructions
# (docs/research/mini-2g-core-address-map.md in rainbos-mini), and five rows in 128 columns.
MODELS = {
    "ipod-4g-mono": dict(done=0x8676C, wheel_in=0x86670, row_text=0x6F7E8, hook=0x86700, import_done=0x31CE0,
                         mailbox=0x40000588, screen=128, shown=6, width=150),
    "ipod-mini-2g": dict(done=0x8255C, wheel_in=0x82460, row_text=0x6C7D4, hook=0x824F0, import_done=0x31980,
                         mailbox=0x40006100, screen=110, shown=5, width=128),
}
SHAPE = MODELS[MODEL]
PROBE_SITES = {"qs_wheel_done": SHAPE["done"]}
MB = SHAPE["mailbox"]
WORDS = {"row": 1, "rows": 2, "scrolled": 3}
TEXT, ABOVE = range(4, 8), range(8, 12)
BODY = range(20, SHAPE["screen"])
ROW_HEIGHT, SHOWN, LIST_TOP, LIST_WIDTH = 18, SHAPE["shown"], 20, SHAPE["width"]
LIST_HEIGHT = ROW_HEIGHT * SHOWN
# The letter's box, as quick_scroll.c draws it: 40 pixels square, the glyph 5 by 7 dots of 4 pixels.
BOX, DOT = 40, 4
BOX_TOP, BOX_LEFT = LIST_TOP + (LIST_HEIGHT - BOX) // 2, (LIST_WIDTH - BOX) // 2
GLYPH_TOP, GLYPH_LEFT = BOX_TOP + (BOX - 7 * DOT) // 2, BOX_LEFT + (BOX - 5 * DOT) // 2

# Choose English, spend the wheel's first four positions, which move nothing, and open Music.
BOOT = "wait 12s\npress select\nwait 1s\nturn 4\nwait 300ms\npress select\nwait 1500ms\n"
# Music's rows with Album Artists after Artists, and each list's count ID, as the probe names its rows file. Podcasts is
# row 5.
LISTS = {"artists": (1, 0x3304), "album-artists": (2, 0x3304), "albums": (3, 0x3302), "songs": (4, 0x3301),
         "genres": (6, 0x3305), "composers": (7, 0x3303)}
# Letter mode comes on once Apple's multiplier reaches 8, after about 1.2 s of fast turning, at the next event that
# reaches another letter: Songs here starts with 880 names under #. Each four positions after that move a letter, and
# fewer carry over to the next event, so the spin ends in events of four, which leave nothing over for the steps. It
# turns a position every 10 ms for a second, then four every 16 ms, which keeps a list of 92 composers from reaching
# its end, where no event reaches another letter, before letter mode comes on. Apple counts an event 20 ms after the
# last as too slow to accelerate.
SPIN = "turn 100\nturn 800 4 16ms\n"
STEPS = 32
# A step of four one-position events, and time for the list to draw it before the screenshot; the wheel keeps its
# speed over the pause.
BACK, ON = "turn -4\nwait 20ms\n", "turn 4\nwait 20ms\n"
STOP = "wait 1s\n"
SLOW = "turn 5\nwait 500ms\n"


def look(tag):
    """Probes the mailbox and takes a screenshot, under a tag."""
    return (f"log @{tag}\n" + "".join(f"probe m{i}\n" for i in (*WORDS.values(), *TEXT, *ABOVE))
            + f"screenshot {tag}.png\n")


def open_row(row):
    """Opens a Music row. The first turn after a screen changes can lose up to four positions, so turn to the top
    first, then four positions more than the row needs."""
    return f"turn -40\nwait 300ms\nturn {5 * row + 4}\nwait 500ms\npress select\nwait 4s\n"


def list_script(row):
    """Open the list, nudge it, spin into letter mode, step back past the top and on past the end, stop, nudge."""
    return (open_row(row) + SLOW + look("nudge") + SPIN + look("enter")
            + "".join(BACK + look(f"back{i}") for i in range(STEPS))
            + "".join(ON + look(f"on{i}") for i in range(STEPS))
            + STOP + look("stopped") + SLOW + look("after"))


# Probe List, the probe's extension list of 40 rows, ends Music after Audiobooks.
EXTENSION_LIST = (open_row(9) + SLOW + look("nudge") + SPIN + look("enter")
                  + "".join(ON + look(f"on{i}") for i in range(3)) + STOP + look("stopped"))
WHEEL_IN = SHAPE["wheel_in"]
SPIN_SHOTS = 20
# Back to the top, a letter an event once letter mode is on, and a pause that ends it and resets the multiplier.
TOP = "turn -400 4\n" + STOP
# Four positions every 16 ms, so that 2 s of them stays inside Genres' 210 rows.
ENTRY = (open_row(6) + "".join(f"turn 10\nscreenshot one{i}.png\n" for i in range(SPIN_SHOTS)) + STOP + TOP
         + "".join(f"turn 40 4\nscreenshot flick{i}.png\n" for i in range(5)) + STOP + TOP
         + "".join(f"turn 24 4 16ms\nscreenshot spin{i}.png\n" for i in range(SPIN_SHOTS))
         + "turn -400 4\nlog @turn\nprobe m1\n" + f"probe-at {WHEEL_IN:#x} m1\n" + "turn 96\nlog @turned\nprobe m1\n"
         + "turn 16 16\nlog @big\nprobe m1\n")
PROBES = "".join(f"probe-define m{i} {MB + 4 * i:#x} w32\n" for i in range(12))
SLOW_SONGS = open_row(3) + "".join(f"{SLOW}screenshot slow{i}.png\n" for i in range(8))
# Artists has seven artists and All here, fewer than Quick Scroll's 32 names.
FAST_ARTISTS = ("press menu\nwait 2s\n" + open_row(1)
                + "".join(f"turn {n}\nscreenshot artists{i}.png\n" for i, n in enumerate((30, 30, 30, -30, -30, -30)))
                + STOP + "screenshot artists-stopped.png\n")
FAST_SONGS = ("press menu\nwait 2s\n" + open_row(3)
              + "".join(f"turn {n}\nscreenshot songs{i}.png\n" for i, n in enumerate((60, 5, 5, -5, -5)))
              + STOP + "screenshot songs-stopped.png\n")
COMPARE = SLOW_SONGS + FAST_ARTISTS
# On 20,000 tracks: open Songs, then spin into letter mode and step on through every letter.
PRESS_SONGS = "turn -40\nwait 300ms\nturn 19\nwait 500ms\nprobe heap\nlog @open\npress select\nwait 20s\n"
BIG = (PRESS_SONGS + SLOW + SPIN + "turn -120\n" + "".join(ON + look(f"on{i}") for i in range(30))
       + "wait 1s\nprobe heap\n")
# The import of 20,000 tracks outlasts the 12 s BOOT waits: 0x31ce0 frees the import's scratch block.
BIG_BOOT = f"run-until {SHAPE['import_done']:#x}\nwait 5s\npress select\nwait 2s\nturn 4\nwait 300ms\npress select\nwait 1500ms\n"
# Apple's Songs row text, called once for each row the list draws, and the wheel handler's exit.
SONGS_ROW_TEXT, WHEEL_OUT = SHAPE["row_text"], SHAPE["done"]


def letter(text, artists):
    """The letter a name files under in Apple's sort, by the rules the stock lists measured follow: the first
    letter without case or accent, '#' before A for anything else, and in Artists after a leading "The "."""
    s = text.lstrip(" ")
    if artists and s[:4].lower() == "the ":
        s = s[4:].lstrip(" ")
    c = unicodedata.normalize("NFD", s[:1])[:1].upper()
    return c if "A" <= c <= "Z" else "#"


def letters(rows, count_id):
    return ["#" if i == 0 and count_id != 0x3301 else letter(t, count_id == 0x3304) for i, t in enumerate(rows)]


def starts(marks):
    return [i for i in range(len(marks)) if i == 0 or marks[i] != marks[i - 1]]


def expected_step(row, way, firsts):
    """Where a step from a row lands: the next letter's first row, or this letter's first, or the one before."""
    if way > 0:
        later = [s for s in firsts if s > row]
        return later[0] if later else row
    earlier = [s for s in firsts if s < row]
    return earlier[-1] if earlier else row


def glyphs():
    """quick_scroll.c's dots for A to Z and #, to read the letter on the screen by."""
    source = (HERE / "quick_scroll.c").read_text()
    table = source[source.index("glyphs[27]"):]
    rows = re.findall(r"\{(\d+(?:, *\d+){6})\}", table)[:27]
    return {ch: tuple(int(v) for v in r.split(",")) for ch, r in zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ#", rows)}


def shown_letter(png, font):
    """The letter in the box over the list, or None when there is no box."""
    pixels = png_pixels(png)
    dark = lambda y, x: pixels[y][x] < 128  # noqa: E731
    # The box's whole outline is dark and its inside light, which no list row draws.
    if not (all(dark(BOX_TOP, BOX_LEFT + i) and dark(BOX_TOP + i, BOX_LEFT) for i in range(BOX))
            and not dark(BOX_TOP + 3, BOX_LEFT + 3)):
        return None
    dots = tuple(sum(16 >> x for x in range(5) if dark(GLYPH_TOP + y * DOT + 2, GLYPH_LEFT + x * DOT + 2))
                 for y in range(7))
    return next((ch for ch, d in font.items() if d == dots), "?")


def probes(log):
    """Each tag's probe values: numbers for the words, text for the row and the row above."""
    out, tag = {}, None
    for line in log.splitlines():
        m = re.search(r"\] @(\S+)$", line)
        if m:
            tag = m[1]
            out[tag] = {}
            continue
        m = re.search(r"probe m(\d+) 0x[0-9a-f]+ = (0x[0-9a-f]+)", line)
        if m and tag:
            out[tag][int(m[1])] = int(m[2], 16)
    result = {}
    for tag, words in out.items():
        def text(rng):
            raw = b"".join(words.get(i, 0).to_bytes(4, "little") for i in rng).split(b"\0")[0]
            return raw.decode("utf-8", "ignore")
        result[tag] = {**{k: words.get(i) for k, i in WORDS.items()}, "text": text(TEXT), "above": text(ABOVE)}
    return result


def times(log, pc):
    """The virtual times, in seconds, at which an address was about to execute, from probe-at lines."""
    return [float(m[1]) for m in re.finditer(rf"(\d+\.\d+) s\] CPU at {pc:#010x}", log)]


class QuickScrollInEmulator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for p in NEEDS:
            if not p.exists():
                raise unittest.SkipTest(f"{p} is missing; see core/test_e2e.py")
        WORK.mkdir(parents=True, exist_ok=True)
        area = build_area(WORK)
        for ext in (HERE, HERE.parent / "album-artists"):
            run(sys.executable, *BUILD_EXT, "--stock", STOCK, "--out", WORK, ext)
        stock_sites = build_ext.sites
        build_ext.sites = lambda sdk: {**stock_sites(sdk), **PROBE_SITES}
        argv = sys.argv
        sys.argv = ["build_ext.py", *map(str, BUILD_EXT[1:]), "--stock", str(STOCK), "--out", str(WORK), str(PROBE)]
        try:
            build_ext.main()
        finally:
            sys.argv, build_ext.sites = argv, stock_sites

        def disk(name, tracks, names, odd, folder="ext"):
            img = WORK / f"disk-{name}.img"
            run(TESTLIB, "--tracks", tracks,
                *(a for n in names for a in ("--add", f"RainbOS/{folder}/{n}.rbx={WORK / n}.rbx")), "--out", img)
            if odd:
                oddnames.patch_image(img)

        disk("odd", 2000, ("quick-scroll", "quick-scroll-probe", "album-artists"), True)
        disk("small", 100, ("quick-scroll",), False)
        disk("bare", 100, (), False)
        disk("big", 20000, ("quick-scroll", "quick-scroll-probe"), False)
        # The same files where the core does not load them: the volume's layout changes how long the disk takes.
        disk("big-bare", 20000, ("quick-scroll", "quick-scroll-probe"), False, "off")

        def start(name, script, disk_name, firmware=area, boot=BOOT):
            (WORK / f"{name}.txt").write_text(PROBES + boot + script)
            out = WORK / name
            shutil.rmtree(out, ignore_errors=True)
            out.mkdir()
            return subprocess.Popen(
                [str(EMU), *EMU_ARGS, "--firmware", str(firmware), "--disk", str(WORK / f"disk-{disk_name}.img"),
                 "--quiet", "--power", "battery", "--script", str(WORK / f"{name}.txt"), "--out",
                 str(out), "--save-disk", str(WORK / f"{name}.img")],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

        big_probes = "".join(f"probe-at {pc:#x} heap\n" for pc in (SONGS_ROW_TEXT, WHEEL_IN, WHEEL_OUT))
        runs = {name: start(name, list_script(row), "odd") for name, (row, _) in LISTS.items()}
        runs["extension-list"] = start("extension-list", EXTENSION_LIST, "odd")
        runs["entry"] = start("entry", ENTRY, "odd")
        runs["quick"] = start("quick", COMPARE, "small")
        runs["stock"] = start("stock", COMPARE + FAST_SONGS, "bare", STOCK)
        runs["bare"] = start("bare", COMPARE + FAST_SONGS, "bare")
        runs["big-quick"] = start("big-quick", big_probes + BIG, "big", boot=BIG_BOOT)
        runs["big-bare"] = start("big-bare", big_probes + BIG, "big-bare", boot=BIG_BOOT)
        runs["big-stock"] = start("big-stock", big_probes + PRESS_SONGS, "big-bare", STOCK, boot=BIG_BOOT)
        cls.logs, cls.loads, cls.rows = {}, {}, {}
        for name, p in runs.items():
            output = p.communicate()[0]
            log = WORK / name / "run.log"
            cls.logs[name] = output + (log.read_text() if log.exists() else "")
            cls.loads[name] = cls.cat(name, "RainbOS/load.txt")
        for name, (_, count_id) in LISTS.items():
            text = cls.cat(name, f"RainbOS/rows-{count_id:04x}.txt")
            cls.rows[name] = text.splitlines() if text is not None else None
        cls.font = glyphs()

    @staticmethod
    def cat(name, path):
        r = subprocess.run([str(TESTLIB), "cat", str(WORK / f"{name}.img"), path], capture_output=True, text=True)
        return r.stdout if r.returncode == 0 else None

    def shot(self, name, tag):
        return (WORK / name / (tag if tag.endswith(".png") else f"{tag}.png")).read_bytes()

    def screen(self, name, shot):
        return screen_rows(self.shot(name, shot), BODY)

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            with self.subTest(name):
                self.assertIn("end of script", log)

    def test_the_extension_loads_and_takes_the_list_methods(self):
        self.assertIn("quick-scroll: fast spins in Songs", self.loads["quick"])
        self.assertIn(f"hook list_wheel at {SHAPE['hook']:#x}", self.loads["quick"])
        self.assertNotIn("quick-scroll", self.loads["bare"] or "")

    def steps(self, name):
        """The probes of the run, and each step's tag, its way and where it started from."""
        seen = probes(self.logs[name])
        out, before = [], seen["enter"]["row"]
        for tag, way in [*((f"back{i}", -1) for i in range(STEPS)), *((f"on{i}", 1) for i in range(STEPS))]:
            out.append((tag, way, before, seen[tag]))
            before = seen[tag]["row"]
        return seen, out

    def test_a_fast_spin_shows_the_letter_and_each_step_lands_on_the_first_row_of_the_next_letter(self):
        for name, (_, count_id) in LISTS.items():
            with self.subTest(name):
                rows = self.rows[name]
                self.assertIsNotNone(rows, "the probe wrote no rows")
                marks = letters(rows, count_id)
                firsts = starts(marks)
                self.assertGreater(len(firsts), 10, "the list has too few letters to test")
                seen, steps = self.steps(name)
                self.assertGreaterEqual(len(rows), 32)
                self.assertEqual(seen["enter"]["rows"], len(rows))
                self.assertEqual(shown_letter(self.shot(name, "enter"), self.font), marks[seen["enter"]["row"]])
                for tag, way, before, now in steps:
                    with self.subTest(step=tag):
                        self.assertEqual(now["row"], expected_step(before, way, firsts))
                        self.assertTrue(rows[now["row"]].startswith(now["text"]))
                        self.assertEqual(shown_letter(self.shot(name, tag), self.font), marks[now["row"]])
                visited = [now["row"] for _, way, _, now in steps if way > 0]
                self.assertEqual(sorted(set(visited)), [s for s in firsts if s >= visited[0]])

    def test_a_jump_puts_its_row_at_the_top_and_the_last_page_stays_full(self):
        for name in LISTS:
            with self.subTest(name):
                seen, steps = self.steps(name)
                rows = seen["enter"]["rows"]
                for tag, _, _, now in steps:
                    self.assertEqual(now["scrolled"], min(now["row"], rows - SHOWN) * ROW_HEIGHT, tag)
                self.assertEqual(steps[STEPS - 1][3]["row"], 0, "back past the top ends on the first row")
                self.assertEqual(steps[STEPS - 1][3]["scrolled"], 0)
        clamped = [name for name in LISTS if self.steps(name)[1][-1][3]["row"] > self.steps(name)[0]["enter"]["rows"]
                   - SHOWN]
        self.assertTrue(clamped, "some list's last letter starts on its last page")

    def test_each_letter_is_one_run_in_the_order_apple_sorts_the_list(self):
        """Apple's own order is the check on the letter rules: they must give each letter one run."""
        for name, (_, count_id) in LISTS.items():
            if name == "album-artists":
                continue
            with self.subTest(name):
                marks = letters(self.rows[name], count_id)
                self.assertEqual(len(starts(marks)), len(set(marks)), "".join(marks[s] for s in starts(marks)))
                self.assertEqual([marks[s] for s in starts(marks)], sorted(set(marks)))

    def test_names_with_punctuation_digits_or_the_land_where_the_list_sorts_them(self):
        artists = self.rows["artists"]
        marks = letters(artists, 0x3304)
        punctuated = [i for i, t in enumerate(artists) if t[:1] in "'(#4"]
        self.assertTrue(punctuated)
        self.assertEqual(set(marks[: max(punctuated) + 1]), {"#"}, "they sort before A, with All")
        the = [i for i, t in enumerate(artists) if t.startswith("The ") and t[4:5].isalpha()]
        self.assertTrue(the)
        self.assertTrue(any(marks[i] != "T" for i in the), "Artists files The names by the word after The")
        # Songs and Composers keep "The" in their sort; the steps test checks every list's landings against these.
        songs = self.rows["songs"]
        titles = [i for i, t in enumerate(songs) if t.startswith("The ")]
        self.assertTrue(titles)
        self.assertEqual({letters(songs, 0x3301)[i] for i in titles}, {"T"})
        seen, steps = self.steps("artists")
        landed = {now["row"] for _, _, _, now in steps}
        self.assertIn(0, landed)
        self.assertTrue(any(artists[r].startswith("The ") for r in landed), "a jump lands on a The name")

    def test_stopping_returns_to_ordinary_scrolling_on_the_row_reached(self):
        for name in LISTS:
            with self.subTest(name):
                seen, steps = self.steps(name)
                last = steps[-1][3]["row"]
                self.assertEqual(seen["stopped"]["row"], last)
                self.assertIsNone(shown_letter(self.shot(name, "stopped"), self.font))
                self.assertEqual(seen["after"]["row"], min(last + 1, seen["enter"]["rows"] - 1))
                self.assertIsNone(shown_letter(self.shot(name, "after"), self.font))

    def test_an_extension_list_on_the_same_screens_scrolls_as_the_core_shows_it(self):
        seen = probes(self.logs["extension-list"])
        self.assertEqual(seen["enter"]["rows"], 40)
        self.assertGreater(seen["enter"]["row"], seen["nudge"]["row"])
        for tag in ("nudge", "enter", "on0", "on1", "on2", "stopped"):
            with self.subTest(tag):
                self.assertTrue(seen[tag]["text"].startswith("Row "))
                self.assertIsNone(shown_letter(self.shot("extension-list", tag), self.font))

    def shown(self, prefix, count):
        return [shown_letter(self.shot("entry", f"{prefix}{i}"), self.font) for i in range(count)]

    def came_on(self, prefix, kind, shot_s):
        shown = self.shown(prefix, SPIN_SHOTS)
        on = next((i for i, letter in enumerate(shown) if letter), None)
        self.assertIsNotNone(on, f"the spin of {kind} never took letter mode in")
        print(f"\nletter mode came on by {(on + 1) * shot_s:.2f} s into a spin of {kind}")
        self.assertNotIn(None, shown[on:])
        return (on + 1) * shot_s

    def test_a_short_fast_flick_does_not_take_letter_mode_in(self):
        """Half a second of four positions every 10 ms doubles Apple's multiplier once at most."""
        self.assertEqual(self.shown("flick", 5), [None] * 5)

    def test_a_sustained_fast_spin_takes_letter_mode_in_after_about_a_second_and_a_quarter(self):
        """The 5.5G takes 1 to 1.6 s. The 4G's multiplier reaches 8 after about 1.2 s, however many positions the
        wheel reports in an event."""
        for prefix, kind, shot_s in (("one", "one position every 10 ms", 0.1),
                                     ("spin", "four positions every 16 ms", 0.096)):
            with self.subTest(kind):
                on = self.came_on(prefix, kind, shot_s)
                self.assertGreaterEqual(on, 1.0)
                self.assertLessEqual(on, 1.6)

    def entry_rows(self):
        """The row after each wheel event of the full turn, and after the 16-position event, by letter."""
        log = self.logs["entry"]
        marks = letters(self.rows["genres"], 0x3305)
        firsts = starts(marks)
        index = lambda row: sum(1 for s in firsts if s <= row) - 1  # noqa: E731
        part = lambda a, b: log[log.index(f"] @{a}"):log.index(f"] @{b}")]  # noqa: E731
        value = r"probe m1 0x[0-9a-f]+ = (0x[0-9a-f]+)"
        turn = [int(v, 16) for v in re.findall(value, part("turn", "turned"))]
        turned = [int(v, 16) for v in re.findall(value, part("turned", "big"))]
        big = int(re.findall(value, log[log.index("] @big"):])[0], 16)
        # The probe before the turn, then at each event's start the row the last one left, the first twice.
        return [index(r) for r in turn[:1] + turn[2:] + turned[:1]], index(turned[-1]), index(big)

    def test_in_letter_mode_four_positions_make_a_letter_and_no_event_moves_more_than_one(self):
        per_event, _, _ = self.entry_rows()
        self.assertEqual(per_event[0], 0, "the spin back went to the top")
        # The row before the turn, then the row each of its 96 events left.
        self.assertEqual(len(per_event), 1 + 96)
        moves = [b - a for a, b in zip(per_event, per_event[1:])]
        self.assertTrue(set(moves) <= {0, 1}, moves)
        self.assertEqual(per_event[-1] - per_event[0], 24, "24 letters to a turn")

    def test_a_big_wheel_event_moves_one_letter(self):
        per_event, before, after = self.entry_rows()
        self.assertEqual(before, per_event[-1])
        self.assertEqual(after, before + 1)

    def test_slow_scrolling_and_short_lists_behave_as_on_stock(self):
        shots = [f"slow{i}.png" for i in range(8)] + [f"artists{i}.png" for i in range(6)] + ["artists-stopped.png"]
        for shot in shots:
            with self.subTest(shot):
                self.assertEqual(self.screen("quick", shot), self.screen("stock", shot))
        self.assertNotEqual(self.screen("stock", "slow0.png"), self.screen("stock", "slow7.png"))

    def test_without_the_extension_the_screens_match_stock(self):
        shots = ([f"slow{i}.png" for i in range(8)] + [f"artists{i}.png" for i in range(6)]
                 + [f"songs{i}.png" for i in range(5)] + ["artists-stopped.png", "songs-stopped.png"])
        for shot in shots:
            with self.subTest(shot):
                self.assertEqual(self.screen("bare", shot), self.screen("stock", shot))
                self.assertIsNone(shown_letter(self.shot("bare", shot), self.font))

    def test_songs_opens_as_fast_on_20000_tracks_and_letters_take_no_memory(self):
        opened, used = {}, {}
        for name in ("big-quick", "big-bare", "big-stock"):
            log = self.logs[name]
            press = float(re.search(r"(\d+\.\d+) s\] @open", log)[1])
            drawn = [t for t in times(log, SONGS_ROW_TEXT) if t > press]
            self.assertGreaterEqual(len(drawn), SHOWN, name)
            opened[name] = drawn[SHOWN - 1] - press
            heap = [int(v) for v in re.findall(r"\] probe heap 0x[0-9a-f]+ = 0x[0-9a-f]+ \((\d+)\)", log)]
            used[name] = heap[0] - heap[-1]
        seen = probes(self.logs["big-quick"])
        self.assertEqual(seen["on0"]["rows"], 20000)
        ins, outs = times(self.logs["big-quick"], WHEEL_IN), times(self.logs["big-quick"], WHEEL_OUT)
        longest = max(b - a for a, b in zip(ins, outs))
        rows = [seen[f"on{i}"]["row"] for i in range(30)]
        print(f"\nSongs on 20,000 tracks opens in {opened['big-quick']:.3f} s with Quick Scroll, "
              f"{opened['big-bare']:.3f} s on the core alone and {opened['big-stock']:.3f} s on stock; opening it and "
              f"stepping on used {used['big-quick']} bytes of heap with Quick Scroll and {used['big-bare']} without; "
              f"the longest wheel event in letter mode took {longest * 1000:.2f} ms; rows reached {rows}")
        self.assertAlmostEqual(opened["big-quick"], opened["big-bare"], delta=0.001)
        # One byte a song would be 20,000; the runs differ by a few bytes of Apple's own scrolling.
        self.assertLess(abs(used["big-quick"] - used["big-bare"]), 64)
        self.assertGreater(len(set(rows)), 20, "letter steps went through the alphabet")
        self.assertGreater(rows[-1], 15000, "the steps jumped by letter, not by row")
        self.assertLess(longest, 0.005)

if __name__ == "__main__":
    unittest.main(verbosity=2)
