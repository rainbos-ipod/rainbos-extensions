#!/usr/bin/env python3
"""End-to-end check of Up Next on the 4G Color, in rainbow-emu --model color.

    python3 up-next/test_up_next_color.py

The 4G Color's suite: test_up_next.py is the 4G mono's, and this one runs its scripts, with 1.2.1's addresses and the
Color's menus, on rainbos-color's core and Up Next built for ipod-4g-color. On testlib disks of 20 silent songs of
70 s, with Up Next and with no extension, it runs at once: queue, references, song-end, album, otg, cancel, clear-end,
list-end, artist-next, removed and stock, as test_up_next.py describes them. Screens are compared with each other,
not with recorded hashes, apart from Options and the question, whose hashes were recorded from runs checked by eye.

Needs rainbos-color (RAINBOS_COLOR_FIRMWARE, else beside this repository), Apple's Firmware-11.4.2.1, rainbow-emu
and testlib, found as rainbos-color's core/test_e2e.py finds them. Everything it writes goes under
build/up-next-color.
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
sys.path.insert(0, str(HERE))
from firmware import BUILD_EXT, ROOT  # noqa: E402
from paths import EMU, STOCK, TESTLIB  # noqa: E402
from test_e2e import png_pixels, run, screen_rows  # noqa: E402
import emu_model  # noqa: E402
import test_up_next as mono  # noqa: E402

WORK = ROOT / "build/up-next-color"
TRACKS, SECONDS = mono.TRACKS, mono.SECONDS
# Below the title bar, whose battery icon moves.
BODY = range(22, 176)
# Now Playing's title, artist and album lines, and its "1 of 20".
NOW_PLAYING_TRACK = range(50, 125)
NOW_PLAYING_POSITION = range(28, 45)
# 1.2.1's stores of the audio object's playing entry, + 0x2a8: 3.1.1's 0xa9210 and 0xa9424.
PLAYING_STORE = 0xC2CE8
PLAYING_CLEAR = 0xC2EFC
# The Color's main menu: Music, Photos, Extras, Settings, Shuffle Songs, Backlight, and Now Playing once a song plays.
# 1.2.1 boots to the language menu about 2 s later than 3.1.1.
SUBSTITUTIONS = ((f"{mono.PLAYING_STORE:#x}", f"{PLAYING_STORE:#x}"), (f"{mono.PLAYING_CLEAR:#x}", f"{PLAYING_CLEAR:#x}"),
                 ("wait 10s\npress select\nwait 1s\nturn 4\n", "wait 12s\npress select\nwait 1s\nturn 4\n"))


def color(script):
    for a, b in SUBSTITUTIONS:
        script = script.replace(a, b)
    return script


# SHA-256 of the screens below the title bar, recorded from runs whose screenshots were checked by eye: Options with
# Play Next highlighted over Play Last and Add to On-The-Go; Options from a hold in Up Next, with Clear Up Next; the
# question, Cancel highlighted over Clear; and a list with no rows.
OPTIONS_SCREEN = "f3ee809ab86ce84a375655aaae1f7f4e72204cdf707e8e73746075eecbd6d889"
EDIT_OPTIONS_SCREEN = "134c1f5a0dcdcaa3a35d5ad06876dd8f1db5595fc4e62004a029320af4eef787"
QUESTION_SCREEN = "0ba07e68927f15d30c71ce94c98ce972d420cb7235ca624df978dc05dd0af4f8"
EMPTY_LIST_SCREEN = "5fd513a5489728b31fa7df9a32cbf020dec64759000a0859486f426512018935"
ROW_HEIGHT = 22


def list_row(png, n, columns=range(0, 3 * 190)):
    """The pixels of row n of a list screen, under the title bar, left of arrows and scroll bar."""
    pixels = png_pixels(png)
    return b"".join(bytes(pixels[y][x] for x in columns) for y in range(22 + ROW_HEIGHT * n, 22 + ROW_HEIGHT * (n + 1)))


RUNS = {"queue": (mono.QUEUE, "up-next", "area"), "song-end": (mono.SONG_END, "up-next", "area"),
        "references": (mono.REFERENCES, "up-next", "area"), "album": (mono.ALBUM, "up-next", "area"),
        "otg": (mono.OTG, "up-next", "area"), "cancel": (mono.CANCEL, "up-next", "area"),
        "clear-end": (mono.CLEARED + mono.TO_SONG_END, "up-next", "area"),
        "list-end": (mono.LAST_SONG + mono.TO_SONG_END, "up-next", "area"),
        "artist-next": (mono.ARTIST_NEXT, "up-next", "area"),
        "removed": (mono.WITHOUT, "none", "area"), "stock": (mono.WITHOUT, "none", "stock")}


class UpNextOnTheColor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for p in emu_model.NEEDS:
            if not p.exists():
                raise unittest.SkipTest(f"{p} is missing; see rainbos-color's core/test_e2e.py")
        WORK.mkdir(parents=True, exist_ok=True)
        area = emu_model.build_area(WORK)
        run(sys.executable, *BUILD_EXT, "--stock", STOCK, "--out", WORK, HERE)
        for disk, names in {"up-next": ("up-next",), "none": ()}.items():
            run(TESTLIB, "--tracks", TRACKS, "--audio", "--seconds", SECONDS,
                *(a for n in names for a in ("--add", f"RainbOS/ext/{n}.rbx={WORK / n}.rbx")),
                "--out", WORK / f"disk-{disk}.img")

        def start(name, script, disk, firmware):
            (WORK / f"{name}.txt").write_text(color(script))
            out = WORK / name
            shutil.rmtree(out, ignore_errors=True)
            out.mkdir()
            return subprocess.Popen(
                [str(EMU), "--firmware", str(area if firmware == "area" else STOCK),
                 "--disk", str(WORK / f"disk-{disk}.img"), *emu_model.EMU_ARGS, "--quiet", "--power", "battery",
                 "--script", str(WORK / f"{name}.txt"), "--out", str(out)],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

        # UP_NEXT_ONLY=queue,otg runs only those; UP_NEXT_REUSE=1 checks the runs already in build/up-next-color.
        names = [n for n in RUNS if not os.environ.get("UP_NEXT_ONLY") or n in os.environ["UP_NEXT_ONLY"].split(",")]
        procs = {} if os.environ.get("UP_NEXT_REUSE") else {name: start(name, *RUNS[name]) for name in names}
        cls.logs = {}
        for name in names:
            output = procs[name].communicate()[0] if name in procs else ""
            log = WORK / name / "run.log"
            cls.logs[name] = output + (log.read_text() if log.exists() else "")

    def shot(self, name, shot):
        return (WORK / name / shot).read_bytes()

    def screen(self, name, shot, rows=BODY):
        return screen_rows(self.shot(name, shot), rows)

    def songs_started(self, name, after, before, at=PLAYING_STORE):
        log = self.logs[name].split(f" s] {after}\n", 1)[1].split(f" s] {before}\n", 1)[0]
        return log.count(f"CPU at {at:#010x}")

    def assert_stopped(self, name, after="cleared"):
        self.assertEqual(self.songs_started(name, after, "end"), 0)
        self.assertEqual(self.songs_started(name, after, "end", PLAYING_CLEAR), 1)

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_holding_select_on_a_song_opens_options(self):
        self.assertEqual(self.screen("queue", "options.png"), OPTIONS_SCREEN)
        self.assertNotEqual(self.screen("queue", "options.png"), self.screen("queue", "closed.png"))

    def test_play_next_and_play_last_play_in_that_order(self):
        # Ñois Faor, the last Play Next, then Kelor Elvelven, then the song after Elwyn in Songs.
        for i, ref in ((1, mono.NOIS), (2, mono.KELOR), (3, mono.FANESIS)):
            with self.subTest(next=i):
                self.assertEqual(self.screen("queue", f"np-next{i}.png", NOW_PLAYING_TRACK),
                                 self.screen("references", f"ref{ref}.png", NOW_PLAYING_TRACK))
        self.assertEqual(self.songs_started("queue", "next", "end"), 3)

    def test_a_song_played_next_plays_when_the_song_before_it_ends(self):
        self.assertEqual(self.songs_started("song-end", "next", "end"), 1)
        self.assertEqual(self.screen("song-end", "np-end.png", NOW_PLAYING_TRACK),
                         self.screen("references", f"ref{mono.KELOR}.png", NOW_PLAYING_TRACK))

    def test_the_playing_song_keeps_playing_while_songs_are_added(self):
        self.assertEqual(self.songs_started("queue", "adds", "next"), 0)
        self.assertEqual(self.screen("queue", "np-after.png", NOW_PLAYING_TRACK),
                         self.screen("queue", "np-start.png", NOW_PLAYING_TRACK))
        # "1 of 23" now, not "1 of 20".
        self.assertNotEqual(self.screen("queue", "np-after.png", NOW_PLAYING_POSITION),
                            self.screen("queue", "np-start.png", NOW_PLAYING_POSITION))

    def test_play_next_on_an_album_puts_its_songs_next_in_order(self):
        album, up_next = self.shot("album", "album.png"), self.shot("album", "up-next.png")
        for n in range(7):
            with self.subTest(row=n):
                self.assertEqual(list_row(up_next, n), list_row(album, n))

    def test_add_to_on_the_go_and_holding_with_nothing_playing_are_apples_add(self):
        self.assertEqual(self.screen("otg", "idle-held.png"), self.screen("otg", "idle-before.png"))
        self.assertNotEqual(self.screen("otg", "otg.png"), self.screen("cancel", "otg.png"))

    def test_holding_select_in_up_next_opens_options_with_clear_up_next(self):
        self.assertEqual(self.screen("cancel", "held.png"), EDIT_OPTIONS_SCREEN)
        self.assertEqual(self.screen("cancel", "question.png"), QUESTION_SCREEN)

    def test_cancel_and_menu_leave_the_queue_as_it_was(self):
        up_next = self.screen("cancel", "up-next.png")
        for shot in ("after-menu.png", "after-cancel.png", "after-question-menu.png", "reopened.png"):
            with self.subTest(shot):
                self.assertEqual(self.screen("cancel", shot), up_next)

    def test_clear_empties_up_next_and_playback_stops_at_the_end_of_the_song(self):
        for shot in ("cleared.png", "reopened.png"):
            with self.subTest(shot):
                self.assertEqual(self.screen("clear-end", shot), EMPTY_LIST_SCREEN)
        for name in ("clear-end", "list-end"):
            with self.subTest(name):
                self.assert_stopped(name)
        self.assertEqual(self.screen("clear-end", "end.png"), self.screen("list-end", "end.png"))

    def test_play_next_on_an_artist_puts_its_songs_next_in_order(self):
        songs, up_next = self.shot("artist-next", "artist-songs.png"), self.shot("artist-next", "up-next.png")
        for n in range(7):
            with self.subTest(row=n):
                self.assertEqual(list_row(up_next, n), list_row(songs, n))
        songs, up_next = self.shot("artist-next", "songs-end.png"), self.shot("artist-next", "up-next-end.png")
        for n in range(7):
            with self.subTest(end_row=n):
                self.assertEqual(list_row(up_next, n), list_row(songs, n))

    def test_with_the_extension_removed_the_player_is_stock(self):
        for shot in ("before.png", "held.png", "otg.png", "np-after.png"):
            with self.subTest(shot):
                self.assertEqual(self.screen("removed", shot), self.screen("stock", shot))
        self.assertEqual(self.screen("removed", "held.png"), self.screen("removed", "before.png"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
