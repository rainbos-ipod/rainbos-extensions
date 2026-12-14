#!/usr/bin/env python3
"""End-to-end check of Lyrics on the 4G Color, in rainbow-emu --model color.

    python3 lyrics/test_lyrics_color.py

The 4G Color's suite: test_lyrics.py is the 4G mono's. It builds rainbos-color's core and Lyrics for ipod-4g-color,
the area with rainbos-color's core/area.py, and testlib disks of 10 silent songs of 300 s with --podcasts and
--lyrics, as test_lyrics.py describes them, and runs the same runs on 1.2.1 but those with Album Art and Long Names,
which are not on the Color: short, long, utf16, utf16be, aac, none, removed, podcast and podcast-removed.

Needs rainbos-color (RAINBOS_COLOR_FIRMWARE, else beside this repository), Apple's Firmware-11.4.2.1, rainbow-emu
and testlib, found as rainbos-color's core/test_e2e.py finds them. Everything it writes goes under
build/lyrics-color, or $LYRICS_WORK.
"""

import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

os.environ["RAINBOS_MODEL"] = "ipod-4g-color"
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from firmware import BUILD_EXT, ROOT  # noqa: E402
from paths import EMU, STOCK, TESTLIB  # noqa: E402
from test_e2e import png_pixels, run, samples, screen_rows  # noqa: E402
import emu_model  # noqa: E402

WORK = Path(os.environ.get("LYRICS_WORK", ROOT / "build/lyrics-color"))

BOOT = "wait 12s\npress select\nwait 1s\nturn 4\nwait 300ms\n"
OPEN = "press select\nwait 2s\n"
STEP = "press select\nwait 1s\n"
DEAD = "turn 4\nwait 300ms\n"


def down(rows):
    return f"turn {5 * rows}\nwait 500ms\n" if rows else ""


# Music > Playlists > Rainbow Test, whose first six songs are Lyrics'.
SHORT, LONG, UTF16, UTF16BE, AAC, NONE = range(6)
RAINBOW_TEST = OPEN + OPEN + OPEN


def play(row):
    return BOOT + RAINBOW_TEST + DEAD + down(row) + OPEN + "wait 2s\n"


def steps(n, prefix):
    return "".join(f"{STEP}screenshot {prefix}{i}.png\n" for i in range(1, n + 1))


# Short Lyrics: Select four times, the scrubber, the rating, the lyrics and the time bar; then twice more round to the
# lyrics and back. Free heap is probed at the rating before the first lyrics, and at the time bar a few seconds after
# each; the report's tick after the end shows what Lyrics holds.
CYCLE = STEP * 3 + "wait 1s\n" + STEP + "wait 3s\nprobe heap\n"
SHORT_RUN = (play(SHORT) + "screenshot np.png\n" + steps(2, "s") + "probe heap\n" + STEP
             + "screenshot s3.png\nwait 1s\n" + STEP + "screenshot s4.png\nwait 3s\nprobe heap\n" + CYCLE + CYCLE
             + "wait 8s\nlog end\n")
# Apple lays out the long text in more than one pass, so its screenshot waits for the last.
LONG_RUN = (play(LONG) + steps(2, "s") + STEP + "wait 1s\nscreenshot s3.png\nturn 40\nwait 1s\n"
            + "screenshot scrolled.png\nturn 3000\nwait 2s\nscreenshot end.png\nwait 12s\nscreenshot idle.png\n"
            + "press menu\nwait 2s\nscreenshot back.png\nlog end\n")
SONG_RUN = {name: play(row) + steps(3, "s") + "log end\n"
            for name, row in (("utf16", UTF16), ("utf16be", UTF16BE), ("aac", AAC), ("none", NONE))}
REMOVED_RUN = play(SHORT) + steps(3, "s") + "log end\n"
# Music's Podcasts row, Rainbow Cast, Long Description.
PODCAST_RUN = BOOT + OPEN + down(4) + OPEN + OPEN + OPEN + "wait 3s\nscreenshot np.png\n" + steps(3, "p") + "log end\n"

def build(work=WORK):
    """Builds the core, the extensions, the firmware area and the disks under work; returns the area."""
    work.mkdir(parents=True, exist_ok=True)
    area = emu_model.build_area(work)
    run(sys.executable, *BUILD_EXT, "--stock", STOCK, "--out", work, HERE)

    def disk(name, exts, extra=()):
        run(TESTLIB, "--tracks", 10, "--audio", "--seconds", 300, "--podcasts", "--lyrics", *extra,
            *(a for n in exts for a in ("--add", f"RainbOS/ext/{n}.rbx={work / n}.rbx")), "--out",
            work / f"disk-{name}.img")

    disk("lyrics", ("lyrics",))
    disk("removed", ())
    return area


def start(name, script, disk, firmware, work=WORK):
    (work / f"{name}.txt").write_text(script)
    out = work / name
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()
    return subprocess.Popen(
        [str(EMU), "--firmware", str(firmware), "--disk", str(work / f"disk-{disk}.img"), *emu_model.EMU_ARGS,
         "--quiet", "--power", "battery", "--script", str(work / f"{name}.txt"), "--out", str(out),
         "--save-disk", str(work / f"{name}.img")],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


# Below the title bar, whose battery icon changes as the emulator charges.
BODY = range(22, 176)


def np_step(png):
    """Which of Now Playing's steps a screenshot shows, from its bar, rows 139 to 149: the rating draws dots there
    and no bar; the scrubber's dark blue diamond crosses the bar's row 143; the time bar fills from its left end,
    which shows on row 139 a second or more into a song."""
    pixels = png_pixels(png.read_bytes())
    row = [pixels[143][x:x + 3] for x in range(0, len(pixels[143]), 3)]
    if bytes.fromhex("cdcacd") not in row:
        return "rating"
    if any(r < 0x20 and g < 0x60 and b > 0x80 for r, g, b in row):
        return "scrubber"
    r, g, b = pixels[139][30:33]
    if b > 0x80 and r < 0x60:
        return "time bar"
    return "other"


# SHA-256 of screens below the title bar, from runs whose screenshots were checked by eye. Each is the show notes with
# the song's title, its length, 5:00, and the lyrics, 1.2.1 leaving out the empty release date line: Short Lyrics'
# three lines with Café and Señor über; Long Lyrics from Line 001, and at its end, Line 239 to Line 241, cut at "song
# goes o" by the 8,192-byte cap; UTF-16 Lyrics' "Sixteen bits ÿé" and "Second  line"; UTF-16BE Lyrics' "Big end
# ÿan"; and AAC Lyrics' "From the ilst". Rainbow Test is the list Menu goes back to, with Long Lyrics playing.
SCREENS = {
    "short": "cebfb09f49f8d71885d2111b1c9dc07cde21c48b30285166da274279b28f11d5",
    "long": "73ab97d11ae44cc8e5b65a533279569a54155898d2a71b7b71d4e593d0330ea5",
    "long-end": "4f9a698114198123dd107cb948e2729730233bf16eeee19b9a47f2e2aaadc40d",
    "utf16": "74542a458854fe964c296a7acc247df70874bd3c13dd00cd6f7804b0d915920f",
    "utf16be": "9346d3416ff3218e5819ddd2492802a2bab68bf73a11dd8a309f37a3627553c2",
    "aac": "ecd0ca9c2b9b206b977279bdd1bdf69fda796c068bc95b371d55eeae59e840c3",
    "rainbow-test": "92675ca6c183c8488694fcbf25359f7977573ff64d6cef1cfc1e172d0918399f",
}


class LyricsOnTheColor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for p in emu_model.NEEDS:
            if not p.exists():
                raise unittest.SkipTest(f"{p} is missing; see rainbos-color's core/test_e2e.py")
        # LYRICS_REUSE=1 checks the runs already in build/lyrics-color.
        reuse = os.environ.get("LYRICS_REUSE")
        area = None if reuse else build()
        runs = {"short": (SHORT_RUN, "lyrics"), "long": (LONG_RUN, "lyrics"),
                "removed": (REMOVED_RUN, "removed"), "podcast": (PODCAST_RUN, "lyrics"),
                "podcast-removed": (PODCAST_RUN, "removed")}
        runs.update({name: (script, "lyrics") for name, script in SONG_RUN.items()})
        only = os.environ.get("LYRICS_RUNS")
        if only:
            runs = {k: v for k, v in runs.items() if k in only.split(",")}
        procs = {} if reuse else {name: start(name, script, disk, area) for name, (script, disk) in runs.items()}
        cls.logs, cls.reports, cls.loads = {}, {}, {}
        for name in runs:
            output = procs[name].communicate()[0] if name in procs else ""
            log = WORK / name / "run.log"
            cls.logs[name] = output + (log.read_text() if log.exists() else "")
            cls.reports[name] = cls.cat(name, "heap.txt")
            cls.loads[name] = cls.cat(name, "load.txt")

    @staticmethod
    def cat(name, path):
        r = subprocess.run([str(TESTLIB), "cat", str(WORK / f"{name}.img"), f"RainbOS/{path}"], capture_output=True)
        return r.stdout.decode(errors="replace") if r.returncode == 0 else ""

    def screen(self, name, shot):
        return screen_rows((WORK / name / shot).read_bytes(), BODY)

    def step(self, name, shot):
        return np_step(WORK / name / shot)

    def heap(self, name):
        lines = self.logs[name].splitlines()
        return [int(line.rsplit("(", 1)[1].rstrip(")")) for line in lines if "probe heap" in line]

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_a_song_with_lyrics_steps_time_bar_scrubber_rating_lyrics_time_bar(self):
        self.assertEqual([self.step("short", f) for f in ("np.png", "s1.png", "s2.png")],
                         ["time bar", "scrubber", "rating"])
        self.assertEqual(self.screen("short", "s3.png"), SCREENS["short"])
        self.assertEqual(self.step("short", "s4.png"), "time bar")

    def test_each_kind_of_tag_shows_its_lyrics(self):
        for name in ("utf16", "utf16be", "aac"):
            self.assertEqual(self.screen(name, "s3.png"), SCREENS[name], name)

    def test_long_lyrics_scroll_to_the_cap_stay_when_idle_and_menu_goes_back(self):
        self.assertEqual(self.screen("long", "s3.png"), SCREENS["long"])
        self.assertNotEqual(self.screen("long", "scrolled.png"), SCREENS["long"])
        self.assertEqual(self.screen("long", "end.png"), SCREENS["long-end"])
        # Past the show notes' ten idle seconds, which take a podcast's back to Now Playing.
        self.assertEqual(self.screen("long", "idle.png"), SCREENS["long-end"])
        self.assertEqual(self.screen("long", "back.png"), SCREENS["rainbow-test"])

    def test_a_song_without_lyrics_and_stock_step_as_stock(self):
        for name, last in (("none", "s3.png"), ("removed", "s3.png")):
            self.assertEqual([self.step(name, f) for f in ("s1.png", "s2.png", last)],
                             ["scrubber", "rating", "time bar"], name)

    def test_podcasts_keep_their_chapter_title_and_show_notes(self):
        for shot in ("np.png", "p1.png", "p2.png", "p3.png"):
            self.assertEqual(self.screen("podcast", shot), self.screen("podcast-removed", shot), shot)
        self.assertEqual(self.step("podcast", "p3.png"), "time bar")

    def test_leaving_the_lyrics_gives_back_what_they_took(self):
        # At the rating before the first lyrics, then at the time bar after each of three visits.
        rating, *after = self.heap("short")
        self.assertEqual(len(after), 3, self.logs["short"])
        self.assertEqual(after[1], after[2])
        self.assertLessEqual(abs(after[0] - after[1]), 16)
        last = samples(self.reports["short"])[-1]
        self.assertEqual(last["ext.lyrics"], "0/8193", self.reports["short"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
