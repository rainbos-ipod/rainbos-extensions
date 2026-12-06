#!/usr/bin/env python3
"""End-to-end check of the Gapless extension in rainbow-emu.

    python3 extensions/gapless/test_gapless.py

Builds the core and Gapless and a firmware area with the core, then boots it in rainbow-emu several runs at once and
records what the I2S output plays with `record`. The music is one signal split into four WAV tracks of awkward
lengths, an album whose songs Songs lists in order. Each frame of the signal carries its own frame number, one more
than its index, as 32 bits across the two channels, so a recording shows exactly which source frame played when.

- on: turns Gapless on in Settings and plays the album. Every source frame plays once, in order, with nothing
  between the tracks.
- again: boots the disk the on run left; Settings shows Gapless On, and the album plays gaplessly again.
- off, core, stock: the album with Gapless left off, on the core with no extension, and on Apple's firmware. Off
  plays what the core plays, with stock's silence at each join; stock plays the same, each track without the last
  1,152 frames the core's WAV fix plays.
- eq-on, eq-whole: Settings > EQ set to R & B, the album with Gapless on, and the same signal as one track on the
  core. The two play the same audio sample for sample.
- next, seek, pause: Next and Play pressed in stock's end-of-file drain, the last 200 ms of the first track, and a
  held Next let go there, with Gapless on and on the core with no extension. Each plays the same source frames in
  the same order as the core does.

Needs what core/test_e2e.py needs, found the same way by core/paths.py, and ticket 0049's probe, which builds the
album: `cd research/0049-gapless/probe && cargo build --release`, or name it with RAINBOW_GAPLESS_PROBE.
Everything it writes goes under build/gapless.
"""

import os
import shutil
import struct
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
CORE = HERE.parent.parent / "core"
sys.path.insert(0, str(CORE))
from paths import EMU, INSTALLER, REPO, STOCK, TESTLIB  # noqa: E402
from test_e2e import AREA_BYTES, png_pixels, run, screen_rows  # noqa: E402

WORK = REPO / "build/gapless"
PROBE = Path(os.environ.get("RAINBOW_GAPLESS_PROBE",
                            REPO / "research/0049-gapless/probe/target/release/gapless-probe"))
RATE = 44100
# Ticket 0049's first album: each length leaves a different short last slot of the WAV decoder's 1,152 frames.
TRACKS = (44417, 30011, 52000, 40000)
TOTAL = sum(TRACKS)
STARTS = [sum(TRACKS[:k]) for k in range(len(TRACKS))]
WAV_SLOT = 1152
SCREEN = range(128)
# Settings' fifth row, where Gapless shows highlighted after Repeat, and the part of it that holds the value.
ROW = range(96, 112)
VALUE_COLUMNS = range(96, 160)

BOOT = "wait 12s\npress select\nwait 1s\n"
# From the main menu: Settings, then down four rows past About, Main Menu, Shuffle and Repeat to Gapless.
TO_SETTING = "turn 14\nwait 300ms\npress select\nwait 1s\nturn 20\nwait 500ms\n"
TOGGLE = "press select\nwait 1s\n"
TOP = "turn -40\nwait 300ms\n"
# Back to the main menu, then Music, Songs. The first turn after Menu can lose up to four positions, so each list is
# turned to its top first.
TO_SONGS = ("press menu\nwait 1500ms\n" + TOP + "press select\nwait 1s\n" + TOP + "turn 19\nwait 300ms\n"
            "press select\nwait 1s\n")
# From boot, with nothing chosen in Settings: the first turn after boot loses four positions. In the emulator the
# core's report, every 10 s of uptime, stops Apple's music tick when it comes during playback with a RainbOS folder
# on the disk, and the next track never starts, with or without Gapless; the wait starts the album just after the
# report at 20 s, so it ends before the one at 30 s. The runs through Settings start later anyway.
TO_SONGS_FROM_BOOT = "wait 5s\npress select\nwait 1s\nturn 19\nwait 300ms\npress select\nwait 1s\n"


# Settings > EQ and its R & B row, from the main menu, with and without Gapless above it; then back to Settings.
RNB = 16
EQ_RNB = "turn 5\nwait 300ms\n" * RNB + "press select\nwait 1s\npress menu\nwait 1s\n"
TO_EQ_WITH_GAPLESS = TO_SETTING + TOGGLE + "turn 15\nwait 500ms\npress select\nwait 1s\n" + EQ_RNB
TO_EQ = "turn 14\nwait 300ms\npress select\nwait 1s\nturn 34\nwait 500ms\npress select\nwait 1s\n" + EQ_RNB


def play(then="wait 8s\n"):
    """Plays the first song, recording from the press."""
    return "record album.wav\npress select\n" + then + "record-stop\n"


# Near the first join: the first track's last frame plays about 1,020 ms after the press, and stock's end-of-file
# drain, the last 180 ms or so, starts about 840 ms after it. Next and Play are pressed in that drain, a held Next is
# let go in it.
NEXT = play("wait 900ms\npress next\nwait 7s\n")
SEEK = play("wait 400ms\nhold next 500ms\nwait 7s\n")
PAUSE = play("wait 900ms\npress play\nwait 1s\npress play\nwait 7s\n")


def split_wav(frames):
    data = b"".join(struct.pack("<HH", (n + 1) >> 16, (n + 1) & 0xFFFF) for n in frames)
    fmt = struct.pack("<HHIIHH", 1, 2, RATE, RATE * 4, 4, 16)
    body = b"WAVE" + b"fmt " + struct.pack("<I", 16) + fmt + b"data" + struct.pack("<I", len(data)) + data
    return b"RIFF" + struct.pack("<I", len(body)) + body


def recording(path):
    """What a recording played, frame by frame: the source frame index, or None for silence."""
    data = path.read_bytes()
    at = data.index(b"data") + 8
    return [None if (hi, lo) == (0, 0) else (hi << 16 | lo) - 1
            for hi, lo in struct.iter_unpack("<HH", data[at:at + (len(data) - at) // 4 * 4])]


def spans(played):
    """A recording as runs, from its first sound to its last: ("src", first source frame, frames) for consecutive
    source frames, ("gap", frames) for silence."""
    first = next(i for i, n in enumerate(played) if n is not None)
    last = max(i for i, n in enumerate(played) if n is not None)
    out = []
    for n in played[first:last + 1]:
        if n is None:
            if out and out[-1][0] == "gap":
                out[-1] = ("gap", out[-1][1] + 1)
            else:
                out.append(("gap", 1))
        elif out and out[-1][0] == "src" and out[-1][1] + out[-1][2] == n:
            out[-1] = ("src", out[-1][1], out[-1][2] + 1)
        else:
            out.append(("src", n, 1))
    return out


def sources(played):
    """The runs of source frames, without the silence between them."""
    return [s[1:] for s in spans(played) if s[0] == "src"]


def order(played):
    """What played in what order, wherever the silences fell: the runs of source frames, a run that carries on
    where the last one ended joined to it."""
    out = []
    for start, n in sources(played):
        if out and sum(out[-1]) == start:
            out[-1] = (out[-1][0], out[-1][1] + n)
        else:
            out.append((start, n))
    return out


def build_area():
    """Builds the core and Gapless, and a firmware area with the core."""
    for p in (STOCK, EMU, INSTALLER, TESTLIB, PROBE):
        if not p.exists():
            raise unittest.SkipTest(f"{p} is missing; see the docstring")
    WORK.mkdir(parents=True, exist_ok=True)
    run(sys.executable, CORE / "build.py", "--stock", STOCK, "--out", WORK / "core")
    run(sys.executable, CORE / "build_ext.py", "--stock", STOCK, "--out", WORK, HERE)
    stock_area = WORK / "stock-area.bin"
    stock_area.write_bytes(STOCK.read_bytes().ljust(AREA_BYTES, b"\0"))
    base = WORK / "base.bin"
    for p in (base, base.with_name(base.name + ".json")):
        p.unlink(missing_ok=True)
    run(INSTALLER, "backup", "--file", stock_area, "--out", base)
    area = WORK / "area.bin"
    run(INSTALLER, "build", "--stock", STOCK, "--base", base, "--patch", WORK / "core/rainbos-core.json",
        "--out", area)
    return area


def build_albums():
    """The album with Gapless on its volume, and without it."""
    media = WORK / "media"
    media.mkdir(exist_ok=True)
    files = []
    for k, (start, n) in enumerate(zip(STARTS, TRACKS), 1):
        f = media / f"part{k}.wav"
        f.write_bytes(split_wav(range(start, start + n)))
        files.append(str(f))
    run(PROBE, "mkimg", "--kind", "wav", "--files", ",".join(files),
        "--add", f"RainbOS/ext/gapless.rbx={WORK / 'gapless.rbx'}", "--out", WORK / "album.img")
    run(PROBE, "mkimg", "--kind", "wav", "--files", ",".join(files), "--out", WORK / "plain.img")
    whole = media / "whole.wav"
    whole.write_bytes(split_wav(range(TOTAL)))
    run(PROBE, "mkimg", "--kind", "wav", "--files", whole, "--out", WORK / "whole.img")


def emulate(area, runs):
    """Boots each run at once, name: (firmware, disk, script), firmware "area" or "stock". Returns each run's log
    and the load.txt it left."""
    procs, logs, loads = {}, {}, {}
    for name, (firmware, disk, script) in runs.items():
        (WORK / f"{name}.txt").write_text(script)
        out = WORK / name
        shutil.rmtree(out, ignore_errors=True)
        (WORK / f"{name}.img").unlink(missing_ok=True)
        out.mkdir()
        procs[name] = subprocess.Popen(
            [str(EMU), "--firmware", str(STOCK if firmware == "stock" else area), "--disk", str(WORK / disk),
             "--board", "0x50013", "--quiet", "--power", "battery", "--script", str(WORK / f"{name}.txt"),
             "--out", str(out), "--save-disk", str(WORK / f"{name}.img")],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for name, p in procs.items():
        output = p.communicate()[0]
        log = WORK / name / "run.log"
        logs[name] = output + (log.read_text() if log.exists() else "")
        r = subprocess.run([str(TESTLIB), "cat", str(WORK / f"{name}.img"), "RainbOS/load.txt"],
                           capture_output=True, text=True)
        loads[name] = r.stdout if r.returncode == 0 else None
    return logs, loads


class GaplessInEmulator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.area = build_area()
        build_albums()
        cls.logs, cls.loads = emulate(cls.area, {
            "on": ("area", "album.img", BOOT + TO_SETTING + "screenshot off.png\n" + TOGGLE + "screenshot on.png\n"
                   + TO_SONGS + play()),
            "off": ("area", "album.img", BOOT + TO_SONGS_FROM_BOOT + play()),
            "core": ("area", "plain.img", BOOT + TO_SONGS_FROM_BOOT + play()),
            "stock": ("stock", "plain.img", BOOT + TO_SONGS_FROM_BOOT + play()),
            "eq-on": ("area", "album.img", BOOT + TO_EQ_WITH_GAPLESS + "screenshot eq.png\n" + TO_SONGS + play()),
            "eq-whole": ("area", "whole.img", BOOT + TO_EQ + "screenshot eq.png\n" + TO_SONGS + play()),
        })
        # The on run leaves Gapless On on its disk, so these runs open Songs as the core's runs do, at the same time.
        logs, loads = emulate(cls.area, {
            "again": ("area", "on.img", BOOT + TO_SETTING + "screenshot again.png\n" + TO_SONGS + play()),
            **{f"{action}-{fw}": ("area", disk, BOOT + TO_SONGS_FROM_BOOT + script)
               for action, script in (("next", NEXT), ("seek", SEEK), ("pause", PAUSE))
               for fw, disk in (("on", "on.img"), ("core", "plain.img"))},
        })
        cls.logs.update(logs)
        cls.loads.update(loads)

    def played(self, name):
        return recording(WORK / name / "album.wav")

    def test_all_runs_finish_their_scripts(self):
        for name, log in self.logs.items():
            self.assertIn("end of script", log, name)

    def test_with_gapless_on_every_frame_plays_once_in_order_with_nothing_between_the_tracks(self):
        self.assertEqual(spans(self.played("on")), [("src", 0, TOTAL)])

    def test_under_an_eq_preset_the_album_plays_as_the_same_audio_in_one_track(self):
        # Apple's interface resends the EQ before each track, which clears the filters' state; Gapless keeps it, so
        # the joins are as seamless after the EQ as before it.
        def audio(name):
            data = (WORK / name / "album.wav").read_bytes()
            frames = list(struct.iter_unpack("<I", data[data.index(b"data") + 8:]))
            first = next(i for i, f in enumerate(frames) if f != (0,))
            return frames[first:first + TOTAL]
        whole, split = audio("eq-whole"), audio("eq-on")
        self.assertEqual(len(split), TOTAL)
        # The EQ changed the signal.
        self.assertNotEqual(sources(self.played("eq-whole"))[0], (0, TOTAL))
        # Up to the album's last slot, which in one track carries zeros the EQ rings into, and in the split album
        # only its real frames.
        n = TOTAL - WAV_SLOT
        self.assertGreater(n, STARTS[-1])
        self.assertTrue(split[:n] == whole[:n])

    def test_the_setting_shows_its_value_and_only_its_value_changes(self):
        off, on = (png_pixels((WORK / "on" / shot).read_bytes()) for shot in ("off.png", "on.png"))
        changed = {(y, x) for y in SCREEN for x in range(len(off[y])) if off[y][x] != on[y][x]}
        self.assertTrue(changed)
        self.assertTrue(all(y in ROW and x in VALUE_COLUMNS for y, x in changed))
        self.assertIn("gapless: Gapless after Repeat, Off", self.loads["on"])

    def test_the_setting_survives_a_restart(self):
        self.assertIn("gapless: Gapless after Repeat, On", self.loads["again"])
        self.assertEqual(screen_rows((WORK / "again" / "again.png").read_bytes(), SCREEN),
                         screen_rows((WORK / "on" / "on.png").read_bytes(), SCREEN))
        self.assertEqual(spans(self.played("again")), [("src", 0, TOTAL)])

    def test_with_gapless_off_the_joins_are_the_cores_and_stocks(self):
        whole = [(start, n) for start, n in zip(STARTS, TRACKS)]
        # The core plays each track whole, stock without its last slot; both leave silence at every join.
        self.assertEqual(sources(self.played("core")), whole)
        self.assertEqual(sources(self.played("stock")), [(start, n - WAV_SLOT) for start, n in whole])
        self.assertEqual(sources(self.played("off")), whole)
        for name in ("off", "core", "stock"):
            gaps = [s[1] for s in spans(self.played(name)) if s[0] == "gap"]
            self.assertEqual(len(gaps), len(TRACKS) - 1, name)
            self.assertTrue(all(g > 0 for g in gaps), (name, gaps))

    def test_next_a_held_next_and_pause_near_a_join_play_what_they_play_without_gapless(self):
        for action in ("next", "seek", "pause"):
            with self.subTest(action):
                on, core = order(self.played(f"{action}-on")), order(self.played(f"{action}-core"))
                self.assertEqual([start for start, _ in on], [start for start, _ in core])
                # The interface acts on a key at its own times, which Gapless's faster music tick moves by a few ms,
                # so a track cut short may stop up to a slot later or earlier.
                for (_, a), (_, b) in zip(on, core):
                    self.assertLessEqual(abs(a - b), WAV_SLOT, (on, core))
                # Each run plays the whole album to its end, after part of the first track or a second time from
                # its start.
                self.assertEqual(sum(on[-1]), TOTAL)


if __name__ == "__main__":
    unittest.main(verbosity=2)
