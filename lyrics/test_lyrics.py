#!/usr/bin/env python3
"""End-to-end check of Lyrics in rainbow-emu.

    python3 lyrics/test_lyrics.py

Builds the core, Lyrics, Album Art, Chapters and Long Names, a firmware area with the core, and testlib disks of 10
silent songs of 300 s with --podcasts and --lyrics, whose Rainbow Test playlist starts with six songs: Short Lyrics
(ID3v2.3, Latin-1, CR LF), Long Lyrics (ID3v2.4, UTF-8, 300 numbered lines, more than Lyrics shows, after a cover),
UTF-16 Lyrics (ID3v2.3, the whole tag unsynchronised, an extended header, UTF-16 with a byte order mark, CR), UTF-16BE
Lyrics (ID3v2.4, the frame unsynchronised with a data length indicator), AAC Lyrics (an .m4a, ©lyr) and No Lyrics.
Then it boots them in rainbow-emu, on battery, all at once, or as a RAINBOW_EMU wrapper queues them:

- short: plays Short Lyrics from Rainbow Test and presses Select four times: the scrubber, the rating, the lyrics and
  the time bar; then goes round to the lyrics and back twice more. Free heap is probed at the rating before the
  first lyrics and at the time bar after each visit.
- long: Long Lyrics to its lyrics; scrolls a little, then to the end; waits past the show notes' idle time; Menu.
- utf16, utf16be, aac: each song to its lyrics. none: No Lyrics, Select three times.
- removed: the same disk without Lyrics: Short Lyrics, Select three times.
- podcast and podcast-removed: Long Description from Rainbow Cast, with and without Lyrics: Select three times, the
  chapter title, the show notes and Now Playing.
- all-* and others-*: a disk with --covers and --long-names and Album Art's covers.bin, with Album Art, Chapters, Long
  Names and Lyrics, and without Lyrics: a long name in Songs and its song with art on Now Playing; the podcast's
  counter, chapter title and show notes; and with Lyrics, AAC Lyrics, whose album has art, to its lyrics and back.

Needs what core/test_e2e.py needs, found the same way by core/paths.py. Everything it writes goes under
build/lyrics-test, or $LYRICS_WORK. RAINBOS_MODEL=ipod-mini-2g runs it on the mini 2G (firmware.py), which has no
Album Art: there the all-* and others-* disks hold Chapters and Long Names, without covers.
"""

import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from firmware import BUILD_EXT, MODEL, ROOT  # noqa: E402
from paths import EMU, STOCK, TESTLIB  # noqa: E402
from test_e2e import png_pixels, run, samples, screen_rows  # noqa: E402
from emu_model import EMU_ARGS, FOUR_G, NEEDS, SCREEN, build_area  # noqa: E402

WORK = Path(os.environ.get("LYRICS_WORK", ROOT / "build/lyrics-test"))

BOOT = "wait 10s\npress select\nwait 1s\nturn 4\nwait 300ms\n"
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

# With the other Now Playing extensions: Songs, whose second row is the long-named first song of the first album,
# which has art, scrolled by Long Names, then that song on Now Playing with Album Art's art; the podcast with
# Chapters' counter, chapter title and show notes; and AAC Lyrics, whose album has art from its songs' covers, through
# its lyrics and back.
SONGS = 3
ART_RUN = (BOOT + OPEN + down(SONGS) + OPEN + DEAD + down(1) + "wait 4s\nscreenshot list.png\n" + OPEN + "wait 2s\n"
           + "screenshot np.png\nlog end\n")
COMBO_LYRICS_RUN = play(AAC) + "screenshot np.png\n" + steps(4, "s") + "log end\n"


# The other Now Playing extensions the all-* runs load with Lyrics: Album Art only where the model has it.
OTHERS = ("album-art", "chapters", "long-names") if FOUR_G else ("chapters", "long-names")


def build(work=WORK):
    """Builds the core, the extensions, the firmware area and the disks under work; returns the area."""
    work.mkdir(parents=True, exist_ok=True)
    area = build_area(work)
    for ext in ("lyrics", *OTHERS):
        run(sys.executable, *BUILD_EXT, "--stock", STOCK, "--out", work, HERE.parent / ext)

    def disk(name, exts, extra=()):
        run(TESTLIB, "--tracks", 10, "--audio", "--seconds", 300, "--podcasts", "--lyrics", *extra,
            *(a for n in exts for a in ("--add", f"RainbOS/ext/{n}.rbx={work / n}.rbx")), "--out",
            work / f"disk-{name}.img")

    disk("lyrics", ("lyrics",))
    disk("removed", ())
    if not FOUR_G:
        disk("all", (*OTHERS, "lyrics"), ("--long-names",))
        disk("others", OTHERS, ("--long-names",))
        return area
    from paths import INSTALLER
    volume = work / "art-volume"
    shutil.rmtree(volume, ignore_errors=True)
    img = work / "disk-art.img"
    library = ("--covers", "--long-names")
    run(TESTLIB, "--tracks", 10, "--audio", "--seconds", 300, "--podcasts", "--lyrics", *library, "--out", img)
    run(TESTLIB, "export", img, volume)
    run(INSTALLER, "covers", "--volume", volume)
    covers = ("--add", f"RainbOS/art/covers.bin={volume / 'RainbOS/art/covers.bin'}")
    disk("all", ("album-art", "chapters", "long-names", "lyrics"), library + covers)
    disk("others", ("album-art", "chapters", "long-names"), library + covers)
    return area


def start(name, script, disk, firmware, work=WORK):
    (work / f"{name}.txt").write_text(script)
    out = work / name
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()
    return subprocess.Popen(
        [str(EMU), *EMU_ARGS, "--firmware", str(firmware), "--disk", str(work / f"disk-{disk}.img"),
         "--quiet", "--power", "battery", "--script", str(work / f"{name}.txt"), "--out", str(out),
         "--save-disk", str(work / f"{name}.img")],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


# Below the title bar, whose battery icon changes as the emulator charges.
BODY = range(20, len(SCREEN))
# Now Playing's bar on each model: the row of its outline's top, the time bar's and the scrubber's widths there, and
# the row of the rating's grey dots.
BAR = {"ipod-4g-mono": (102, 140, 144, 106), "ipod-mini-2g": (84, 118, 122, 88)}[MODEL]


def np_step(png):
    """Which of Now Playing's steps a screenshot shows, from its bar: on the 4G mono the time bar's outline is 140
    pixels wide on row 102 (and 110), the scrubber's 144, and the rating draws grey dots there instead."""
    top, time_bar, scrubber, rating = BAR
    pixels = png_pixels(png.read_bytes())
    edge = sum(p < 128 for p in pixels[top])
    if edge == time_bar:
        return "time bar"
    if edge == scrubber:
        return "scrubber"
    if RATING_GREY in pixels[rating]:
        return "rating"
    return "other"


RATING_GREY = 184
# SHA-256 of screens below the title bar, from runs whose screenshots were checked by eye. Each is the show notes with
# the song's title, its length, 5:00, an empty release date line, and the lyrics: Short Lyrics' three lines with
# Café and Señor über; Long Lyrics from Line 001, and at its end, Line 239 to Line 241, cut at "song goes o" by the
# 8,192-byte cap, with the scroll bar at the bottom (on the mini 2G, three lines show); UTF-16 Lyrics' "Sixteen bits ÿé" and "Second  line" (the font
# has no ☺); UTF-16BE Lyrics' "Big end ÿan"; and AAC Lyrics' "From the ilst". Rainbow Test is the list Menu goes
# back to, with Long Lyrics playing.
SCREENS = {
    "ipod-4g-mono": {
        "short": "8867de3fd1adf5c7323051c7f067600d22923f3c543439f8aec9a1b494682f78",
        "long": "08b1a142339bb4d702f10e94d428817961ab49fd8799a01289f2d2fe0f3b2c30",
        "long-end": "265abddb17581685079225e5acbf2e43aaa38d6f7fc1cfd6dc15547ad9214778",
        "utf16": "e3106f83619cce4ef2c0d3e42fc00ed561a8018218fc571e2905d39786c8173d",
        "utf16be": "178e189251bf428e63901d7546ac80a6e6ae21ff5bff9c58deca501ca1324451",
        "aac": "aa31343b980e61a23b5ad77047a7df11f71854b876c6813c6cca8a2f2298c0eb",
        "rainbow-test": "0e7bb06ff847c289bbc2a59f660f2208e366c4ca616aeb2dcb5d3d78f6145672",
    },
    "ipod-mini-2g": {
        "short": "69c8980a897fc96a5ab24f67980edf96b48ccf34d20d19b5330da8240c30d7c2",
        "long": "cc187ca0b0013862c430218642b2c4eac2c6d9b9a823307f197818be8c6fe3f7",
        "long-end": "8e8e4f6eec569b414f7bdc32743941035305b14fdce0054e2a423c2bb5b27a0b",
        "utf16": "78856b79a650c07001dff6d078001708879e886fde23f696561eb51456be58f6",
        "utf16be": "70f44da48192b56c79e80fa85b1011823246716b6b33f104d08ef94765501da9",
        "aac": "73f3c8f70f1ac0d0504425167993e4860704caa373dd97f7b11d9749a323d24b",
        "rainbow-test": "c464b784f52116dd93ffb2f9d85d5e6b3836022748e2391aa9c5a6e4d79d11f3",
    },
}[MODEL]


class LyricsInEmulator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for p in NEEDS:
            if not p.exists():
                raise unittest.SkipTest(f"{p} is missing; see core/test_e2e.py")
        area = build()
        runs = {"short": (SHORT_RUN, "lyrics"), "long": (LONG_RUN, "lyrics"),
                "removed": (REMOVED_RUN, "removed"), "podcast": (PODCAST_RUN, "lyrics"),
                "podcast-removed": (PODCAST_RUN, "removed")}
        runs.update({name: (script, "lyrics") for name, script in SONG_RUN.items()})
        runs.update({"all-art": (ART_RUN, "all"), "others-art": (ART_RUN, "others"),
                     "all-podcast": (PODCAST_RUN, "all"), "others-podcast": (PODCAST_RUN, "others"),
                     "all-lyrics": (COMBO_LYRICS_RUN, "all")})
        only = os.environ.get("LYRICS_RUNS")
        if only:
            runs = {k: v for k, v in runs.items() if k in only.split(",")}
        procs = {name: start(name, script, disk, area) for name, (script, disk) in runs.items()}
        cls.logs, cls.reports, cls.loads = {}, {}, {}
        for name, p in procs.items():
            output = p.communicate()[0]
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

    def test_album_art_chapters_and_long_names_work_with_lyrics(self):
        for shot in ("list.png", "np.png"):
            self.assertEqual(self.screen("all-art", shot), self.screen("others-art", shot), shot)
        for shot in ("np.png", "p1.png", "p2.png"):
            self.assertEqual(self.screen("all-podcast", shot), self.screen("others-podcast", shot), shot)
        self.assertEqual(self.screen("all-lyrics", "s3.png"), SCREENS["aac"])
        self.assertEqual([self.step("all-lyrics", f) for f in ("np.png", "s1.png", "s2.png", "s4.png")],
                         ["time bar", "scrubber", "rating", "time bar"])
        self.assertNotIn("refuse", self.loads["all-art"])
        self.assertEqual(self.loads["all-art"].count("\nload "), 1 + len(OTHERS), self.loads["all-art"])


if __name__ == "__main__":
    unittest.main()
