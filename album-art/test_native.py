#!/usr/bin/env python3
"""Album Art's player code run natively, under AddressSanitizer and UndefinedBehaviorSanitizer.

    python3 album-art/test_native.py

harness.c includes album_art.c and update.c and links jpeg.c and png.c, over files held in memory. Every test file is
made here from generated pixels by pictures.py, so nothing here holds Apple's bytes. The cases:

- Damaged pictures and tags, ticket 0153: each crash or hang the decoders' audit found, and a bounded fuzz run.

Needs clang. Everything it writes goes under build/album-art-native.
"""

import shutil
import struct
import subprocess
import sys
import unittest
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
from firmware import FIRMWARE, ROOT  # noqa: E402
import pictures as P  # noqa: E402

WORK = ROOT / "build/album-art-native"
HARNESS = WORK / "harness"
# How close a decode must be to the picture it came from: the means of 8 x 8 blocks of greys, as the emulator test
# compares the player's pictures with the installer's.
MEAN_TOLERANCE, MAX_TOLERANCE = 8, 24


def build():
    WORK.mkdir(parents=True, exist_ok=True)
    cc = shutil.which("clang") or shutil.which("cc")
    if not cc:
        raise unittest.SkipTest("no clang")
    subprocess.run([cc, "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-g", "-O1", "-DNATIVE_TEST",
                    "-Wno-pointer-to-int-cast", "-Wno-int-to-pointer-cast", "-I", str(FIRMWARE / "sdk"), "-I",
                    str(HERE), str(HERE / "harness.c"), str(HERE / "jpeg.c"), str(HERE / "png.c"), "-o",
                    str(HARNESS)], check=True)


def harness(*args, timeout=60):
    r = subprocess.run([str(HARNESS), *map(str, args)], capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        raise AssertionError(f"harness {' '.join(map(str, args))} exited {r.returncode}:\n{r.stdout}\n{r.stderr}")
    return r.stdout


def put(name, data):
    path = WORK / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def setUpModule():
    build()


class DamagedPictures(unittest.TestCase):
    """Ticket 0153: no crash, memory error or endless loop, whatever a picture or tag holds."""

    def test_a_picture_one_pixel_wide_or_high_decodes_without_writing_past_its_cells(self):
        for name, data in (("1x1.png", P.png([[(200, 10, 10)]])), ("1x1.jpg", P.jpeg([[(200, 10, 10)]])),
                           ("1x9.png", P.png(P.gradient(1, 9))), ("9x1.jpg", P.jpeg(P.gradient(9, 1)))):
            with self.subTest(name):
                out = harness("decode", put(name, data))
                self.assertRegex(out, r"^ART (png|jpeg) \d+x\d+ 1/1")

    def test_a_huffman_table_with_more_codes_than_fit_is_refused(self):
        # 255 codes of length 1: only two fit.
        dht = b"\xff\xc4" + struct.pack(">HB", 2 + 1 + 16 + 255, 0) + bytes([255] + [0] * 15) + bytes(255)
        out = harness("decode", put("dht-over.jpg", b"\xff\xd8" + dht + b"\xff\xd9"))
        self.assertEqual(out.strip(), "SKIP jpeg BROKEN")
        # The same with too many at a longer length, after a full table at a shorter one.
        counts = [0, 4] + [0] * 6 + [1] + [0] * 7
        dht = b"\xff\xc4" + struct.pack(">HB", 2 + 1 + 16 + 5, 0) + bytes(counts) + bytes(5)
        out = harness("decode", put("dht-over-2.jpg", b"\xff\xd8" + dht + b"\xff\xd9"))
        self.assertEqual(out.strip(), "SKIP jpeg BROKEN")

    def test_a_deflate_block_whose_code_lengths_break_off_is_refused_after_a_jpeg_left_its_tables(self):
        # A JPEG DC table of symbols above 15 fills the memory inflate's code lengths share.
        dht = b"\xff\xc4" + struct.pack(">HB", 2 + 1 + 16 + 12, 0) + bytes([0, 0, 0, 12] + [0] * 12) + bytes(
            range(0xc8, 0xd4))
        jpeg = put("dc-syms.jpg", b"\xff\xd8" + dht + b"\xff\xd9")
        # A dynamic block that ends inside its code lengths: the header, then nothing.
        raw = bytes([0b00000101, 0, 0, 0, 0, 0, 0, 0])
        ihdr = struct.pack(">IIBBBBB", 8, 8, 8, 0, 0, 0, 0)
        png = (b"\x89PNG\r\n\x1a\n" + P._chunk(b"IHDR", ihdr) + P._chunk(b"IDAT", b"\x78\x9c" + raw)
               + P._chunk(b"IEND", b""))
        out = harness("decode", jpeg, put("dyn-broken.png", png))
        self.assertEqual(out.splitlines()[-1], "SKIP png BROKEN")

    def test_an_id3_frame_size_that_wraps_past_the_end_of_memory_ends_the_tag(self):
        frame = b"TXXX" + struct.pack(">I", 0xfffffff6) + b"\0\0"
        body = frame + bytes(100)
        song = b"ID3\x03\0\0" + P.syncsafe(len(body)) + body
        out = harness("song", put("id3-wrap.mp3", song), timeout=20)
        self.assertEqual(out.split()[0], "NONE")

    def test_a_huge_picture_cut_short_is_refused_at_once(self):
        small = P.jpeg(P.gradient(16, 16, colour=False), mode="grey")
        # 5,000 pixels square of black, which deflate holds in 25 KB.
        ihdr = struct.pack(">IIBBBBB", 5000, 5000, 8, 0, 0, 0, 0)
        black = (b"\x89PNG\r\n\x1a\n" + P._chunk(b"IHDR", ihdr)
                 + P._chunk(b"IDAT", zlib.compress(bytes(5001 * 5000), 9)) + P._chunk(b"IEND", b""))
        for name, data in (("huge.jpg", P.jpeg_size(small, 65535, 65535)), ("huge.png", black)):
            with self.subTest(name):
                out = harness("decode", put(name, data), timeout=20)
                self.assertTrue(out.startswith("SKIP"), out)

    def test_a_bounded_fuzz_run_of_the_decoders_and_tag_readers_finds_nothing(self):
        seeds = [
            put("fuzz/grey.jpg", P.jpeg(P.gradient(40, 24, colour=False), mode="grey")),
            put("fuzz/ycc.jpg", P.jpeg(P.gradient(24, 40), restart=2)),
            put("fuzz/rgb.jpg", P.jpeg(P.gradient(24, 24), mode="rgb")),
            put("fuzz/rgb.png", P.png(P.gradient(30, 20), filters="cycle")),
            put("fuzz/pal.png", P.png([[(x + y) % 4 for x in range(20)] for y in range(20)], colour="palette",
                                      palette=[(0, 0, 0), (90, 90, 90), (180, 180, 180), (255, 255, 255)])),
            put("fuzz/ga16.png", P.png([[(x * 8, 255 - y * 8) for x in range(16)] for y in range(16)],
                                       colour="grey-alpha", depth=16)),
            put("fuzz/tag.mp3", P.id3([("TIT2", P.text_frame("t")),
                                        ("APIC", P.apic(P.jpeg(P.gradient(16, 16)), description="d"))])),
            put("fuzz/tag24.mp3", P.id3([("APIC", P.apic(P.png(P.gradient(8, 8)), mime="image/png"))], version=4)),
            put("fuzz/song.m4a", P.m4a([(P.jpeg(P.gradient(16, 16)), 13)])),
        ]
        out = harness("fuzz", 3000, 0x0153, *seeds, timeout=600)
        self.assertIn("fuzzed", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
