#!/usr/bin/env python3
"""Album Art's player code run natively, under AddressSanitizer and UndefinedBehaviorSanitizer.

    python3 album-art/test_native.py

harness.c includes album_art.c and update.c and links jpeg.c and png.c, over files held in memory. Every test file is
made here from generated pixels by pictures.py, so nothing here holds Apple's bytes. The cases:

- Damaged pictures and tags, ticket 0153: each crash or hang the decoders' audit found, and a bounded fuzz run.
- Pictures that come out right, ticket 0155: iTunes' ID3v2.4 tags with plain frame sizes, cut-off JPEGs, a white
  PNG decoded at 1/8, a short write to update.tmp, transparency, and RGB JPEGs, each compared with a correct decode.
- Finding every cover, ticket 0156: every picture in a file tried, front cover first; every song of an album, within
  a time; long descriptions; skipped albums remembered so later ones get their turn; albums counted, not pictures;
  PNGs of 1, 2 and 4 bits.
- iOpenPod's thumbnails, ticket 0157: an album takes its songs' F1060 thumbnail first and its embedded covers only
  when none of its songs has one, by the database ID or the mhit's image ID, with an ArtworkDB laid out as iOpenPod
  writes it.
- Keeping the art, ticket 0154: whole runs of Update Album Art over a volume in memory, with an open of covers.bin
  that fails, a covers.bin of a newer version, a covers.new left over, and disk mode unmounting during the write.
- No art folder, ticket 0201: a run on a volume without RainbOS/art makes it, with the harness acting as FAT32 and as
  HFS+, and on HFS+ an empty covers.bin beside a whole covers.new is replaced.
- File sizes on HFS+, ticket 0204: covers.bin, covers.new, an MP4 song and an .ithmb a whole number of 4,096-byte
  blocks long, whose seek to the end HFS+ answers with 1, and 70 new albums, past update.tmp's 64 pictures in 9 blocks.
- Window reads, ticket 0282: lengths over the window, offset + n wrapping and offsets past the file are refused, and
  a database whose string offset is near the end of memory is refused without faulting.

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

    def test_an_id3v2_4_frame_size_that_wraps_ends_the_tag(self):
        # Not syncsafe, so the plain sizes are tried, where 10 + 0xfffffff6 wraps back to the frame.
        frame = b"APIC" + struct.pack(">I", 0xfffffff6) + b"\0\0"
        body = frame + bytes(100)
        song = b"ID3\x04\0\0" + P.syncsafe(len(body)) + body
        out = harness("song", put("id3-wrap-24.mp3", song), timeout=20)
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


ARTIST = "Rainbow Native"


def song_path(n):
    return f":iPod_Control:Music:F00:S{n:03}.mp3"


def make_volume(name, albums, covers=None, extra=None, thumbnails=None, by_image=False, art_folder=True):
    """A folder laid out as the player's volume: albums maps each album's name to its songs' files, made by
    pictures.py; covers is a covers.bin's bytes; extra maps volume paths to bytes. thumbnails maps an album's name to
    a picture for each of its songs, or None, which iOpenPod's ArtworkDB and F1060_1.ithmb hold; by_image links them
    by the image ID at the mhit's +0x160, in a longer mhit, rather than by its database ID. Without art_folder it
    has RainbOS but no RainbOS/art."""
    root = WORK / "volumes" / name
    shutil.rmtree(root, ignore_errors=True)
    tracks, images, ithmb, n = [], [], b"", 0
    for album, songs in albums.items():
        for k, data in enumerate(songs):
            n += 1
            path = song_path(n)
            f = root / path.lstrip(":").replace(":", "/")
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(data)
            thumb = (thumbnails or {}).get(album, [None] * len(songs))[k]
            image_id = 100 + n if thumb is not None else 0
            tracks.append((path, album, ARTIST, 0x1000 + n) + ((image_id,) if by_image else ()))
            if thumb is not None:
                images.append((image_id, 0 if by_image else 0x1000 + n, [(1060, 1, len(ithmb), 320, 320, 640)]))
                ithmb += P.rgb565(thumb)
    db = root / "iPod_Control/iTunes/iTunesDB"
    db.parent.mkdir(parents=True, exist_ok=True)
    db.write_bytes(P.itunesdb(tracks, mhit_bytes=0x184 if by_image else 0x148))
    if images:
        (root / "iPod_Control/Artwork").mkdir(parents=True, exist_ok=True)
        (root / "iPod_Control/Artwork/ArtworkDB").write_bytes(P.artworkdb(images))
        (root / "iPod_Control/Artwork/F1060_1.ithmb").write_bytes(ithmb)
    (root / ("RainbOS/art" if art_folder else "RainbOS")).mkdir(parents=True, exist_ok=True)
    if covers is not None:
        (root / "RainbOS/art/covers.bin").write_bytes(covers)
    for path, data in (extra or {}).items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(data)
    return root


def run_update(volume, *options):
    """Update Album Art over the volume: what it printed, and the volume as it left it."""
    out = volume.with_name(volume.name + "-after")
    shutil.rmtree(out, ignore_errors=True)
    printed = harness("run", volume, out, *options)
    return printed, out


def said(printed):
    return [line[len("says: "):] for line in printed.splitlines() if line.startswith("says: ")]


def cover_song(colour=(20, 20, 20)):
    return P.id3([("TALB", P.text_frame("x")), ("APIC", P.apic(P.png(P.flat(64, 64, colour)), mime="image/png"))])


PLAIN_SONG = P.id3([("TIT2", P.text_frame("no picture"))])
# An old album the installer made art for: a picture all of the darkest shade.
OLD_PICTURE = bytes([0xff]) * 576
OLD = {P.key("Old Art", ARTIST): OLD_PICTURE, P.key("Old None", ARTIST): None}


class KeepingTheArt(unittest.TestCase):
    """Ticket 0154: the art already made survives everything Update Album Art does."""

    albums = {"Old Art": [cover_song()], "Old None": [PLAIN_SONG], "New Art": [cover_song((240, 240, 240))],
              "New None": [PLAIN_SONG]}

    def assert_kept_and_added(self, after):
        new = P.read_covers((after / "RainbOS/art/covers.bin").read_bytes())
        for k, picture in OLD.items():
            self.assertIn(k, new)
            self.assertEqual(new[k], picture)
        self.assertIsNotNone(new[P.key("New Art", ARTIST)])
        self.assertIsNone(new[P.key("New None", ARTIST)])
        self.assertEqual(len(new), 4)

    def test_a_run_finds_the_new_albums_and_keeps_the_old(self):
        printed, after = run_update(make_volume("plain", self.albums, P.covers_file(OLD)))
        self.assertEqual(said(printed), ["2 new albums. Added art for 1. 1 has no art."])
        self.assert_kept_and_added(after)
        self.assertIn("open files: 0", printed)

    def test_an_open_of_covers_bin_that_fails_at_boot_and_once_more_is_tried_again(self):
        # The open at boot and the run's first fail; the run tries again at its next event.
        printed, after = run_update(make_volume("fail-open", self.albums, P.covers_file(OLD)),
                                    "--fail-open", "RainbOS/art/covers.bin=1:2:-12")
        self.assertEqual(said(printed), ["2 new albums. Added art for 1. 1 has no art."])
        self.assert_kept_and_added(after)

    def test_a_covers_bin_that_never_opens_is_left_as_it_is(self):
        volume = make_volume("never-opens", self.albums, P.covers_file(OLD))
        printed, after = run_update(volume, "--fail-open", "RainbOS/art/covers.bin=1:100:-19")
        self.assertEqual(said(printed), ["Could not read the art file. Try again later."])
        self.assertEqual((after / "RainbOS/art/covers.bin").read_bytes(), P.covers_file(OLD))

    def test_without_covers_bin_a_run_writes_one_from_nothing(self):
        printed, after = run_update(make_volume("absent", self.albums))
        self.assertEqual(said(printed), ["4 new albums. Added art for 2. 2 have no art."])
        self.assertEqual(len(P.read_covers((after / "RainbOS/art/covers.bin").read_bytes())), 4)

    def test_without_rainbos_art_a_run_makes_the_folder_and_writes_covers_bin_on_fat_and_hfs_plus(self):
        # Ticket 0201: on HFS+ a folder that is not there will not list, and on both no file opens in it.
        for options in ((), ("--hfs",)):
            with self.subTest(options):
                printed, after = run_update(make_volume("no-folder", self.albums, art_folder=False), *options)
                self.assertIn("no RainbOS\\art\\covers.bin", printed)
                self.assertNotIn("could not open covers.bin", printed)
                self.assertIn("harness: made RainbOS\\art", printed)
                self.assertEqual(said(printed), ["4 new albums. Added art for 2. 2 have no art."])
                self.assertEqual(len(P.read_covers((after / "RainbOS/art/covers.bin").read_bytes())), 4)

    def test_on_hfs_plus_a_run_with_rainbos_art_writes_covers_bin_and_makes_no_folder(self):
        printed, after = run_update(make_volume("hfs-folder", self.albums, P.covers_file(OLD)), "--hfs")
        self.assertNotIn("harness: made", printed)
        self.assertEqual(said(printed), ["2 new albums. Added art for 1. 1 has no art."])
        self.assert_kept_and_added(after)

    def test_on_hfs_plus_an_empty_covers_bin_beside_a_whole_covers_new_is_replaced(self):
        # A copy cut short before its first byte: HFS+ answers the seek to the end of the empty covers.bin with 1.
        volume = make_volume("hfs-empty", self.albums, b"", {"RainbOS/art/covers.new": P.covers_file(OLD),
                                                              "RainbOS/art/covers.base": bytes(8)})
        printed, after = run_update(volume, "--hfs", "--runs", 0)
        self.assertIn("finished copying covers.new over covers.bin", printed)
        self.assertEqual((after / "RainbOS/art/covers.bin").read_bytes(), P.covers_file(OLD))

    def test_a_covers_bin_of_a_newer_version_is_left_as_it_is(self):
        newer = bytearray(P.covers_file(OLD))
        newer[4] = 3
        printed, after = run_update(make_volume("newer", self.albums, bytes(newer)))
        self.assertEqual(said(printed), ["The art file is from a newer Album Art. Update RainbOS."])
        self.assertEqual((after / "RainbOS/art/covers.bin").read_bytes(), bytes(newer))
        self.assertFalse((after / "RainbOS/art/covers.new").exists())

    def test_a_covers_new_left_whole_never_replaces_a_covers_bin_written_since(self):
        # covers.new from an older covers.bin, as a copy cut short left it before the installer wrote the art again.
        stale = P.covers_file({P.key("Gone", ARTIST): OLD_PICTURE})
        volume = make_volume("stale-new", self.albums, P.covers_file(OLD), {"RainbOS/art/covers.new": stale})
        printed, after = run_update(volume, "--runs", 0)
        self.assertIn("covers.new was made from another covers.bin", printed)
        self.assertEqual((after / "RainbOS/art/covers.bin").read_bytes(), P.covers_file(OLD))
        self.assertEqual((after / "RainbOS/art/covers.new").read_bytes(), b"")

    def test_a_copy_of_covers_new_cut_short_is_finished_at_the_next_boot(self):
        # The run's copy over covers.bin fails: the third open of covers.bin, after the one at boot and the one that
        # checks covers.new was made from it.
        volume = make_volume("copy-cut", self.albums, P.covers_file(OLD))
        printed, after = run_update(volume, "--fail-open", "RainbOS/art/covers.bin=3:1:-12")
        self.assertIn("could not copy covers.new over covers.bin", printed)
        self.assertEqual((after / "RainbOS/art/covers.bin").read_bytes(), P.covers_file(OLD))
        printed, again = run_update(after, "--runs", 0)
        self.assertIn("finished copying covers.new over covers.bin", printed)
        self.assert_kept_and_added(again)
        self.assertEqual((again / "RainbOS/art/covers.new").read_bytes(), b"")

    def test_a_copy_over_covers_bin_that_fails_partway_is_finished_at_the_next_boot(self):
        volume = make_volume("copy-partway", self.albums, P.covers_file(OLD))
        printed, after = run_update(volume, "--short-write", "RainbOS/art/covers.bin=1")
        self.assertEqual(said(printed), ["Could not write the art."])
        printed, again = run_update(after, "--runs", 0)
        self.assertIn("finished copying covers.new over covers.bin", printed)
        self.assert_kept_and_added(again)

    def test_a_failed_write_of_a_batch_writes_each_album_once_when_the_run_ends(self):
        # A batch full of skipped albums and one made; the batch's write of covers.new fails, and the run's end
        # writes it.
        skip = P.id3([("APIC", P.apic(progressive(P.jpeg(P.gradient(16, 16)))))])
        albums = {f"Skip {n:03}": [skip] for n in range(127)}
        albums.update({"Made": [cover_song()], "Later": [cover_song()]})
        # The opens at boot and at the run's start look for a covers.new left whole; the batch's write is the third.
        printed, after = run_update(make_volume("batch-write", albums), "--fail-open",
                                    "RainbOS/art/covers.new=3:1:-12")
        self.assertIn("album-art: could not write the batch; the run ends", printed)
        data = (after / "RainbOS/art/covers.bin").read_bytes()
        n = struct.unpack_from("<I", data, 12)[0]
        keys = [struct.unpack_from("<Q", data, 32 + 12 * i)[0] for i in range(n)]
        self.assertEqual(keys, sorted(set(keys)), "each album once")
        self.assertEqual(len(data), 32 + 12 * n + 576 * struct.unpack_from("<I", data, 20)[0])

    def test_an_unmount_inside_the_write_opens_nothing_after_it_and_keeps_covers_bin(self):
        volume = make_volume("unmount", self.albums, P.covers_file(OLD))
        printed, after = run_update(volume, "--unmount-at-write", "RainbOS/art/covers.new=1")
        self.assertIn("opened after the unmount: 0", printed)
        self.assertIn("open files: 0", printed)
        self.assertEqual(said(printed), ["Stopped for a USB connection."])
        self.assertEqual((after / "RainbOS/art/covers.bin").read_bytes(), P.covers_file(OLD))


def decode(name, data, kind="decode"):
    """What the harness says of a picture or song, and the picture it made as greys, or None."""
    path = put(name, data)
    out = WORK / (name + ".out")
    out.unlink(missing_ok=True)
    printed = harness(kind, path, out) if kind == "song" else harness("decode", path)
    if kind == "decode" and printed.startswith("ART"):
        printed = harness("song", put(name + ".mp3", P.id3([("APIC", P.apic(data))])), out)
    return printed.strip(), (P.shades_to_greys(out.read_bytes()) if out.exists() else None)


class PicturesComeOutRight(unittest.TestCase):
    """Ticket 0155: a cover read is a picture that looks like the cover."""

    def assert_like(self, greys, source, ycbcr=False):
        self.assertIsNotNone(greys)
        ours, want = P.block_means(greys), P.expected_means(source, ycbcr=ycbcr)
        diffs = [abs(a - b) for a, b in zip(ours, want)]
        self.assertLessEqual(sum(diffs) / len(diffs), MEAN_TOLERANCE, (sum(diffs) / len(diffs), max(diffs)))
        self.assertLessEqual(max(diffs), MAX_TOLERANCE, (sum(diffs) / len(diffs), max(diffs)))

    def test_an_id3v2_4_tag_with_plain_frame_sizes_gives_the_whole_picture(self):
        source = P.gradient(96, 96, colour=False)
        cover = P.png(source, colour="grey")
        self.assertGreater(len(cover), 127, "a size whose plain and syncsafe readings differ")
        for name, frames in (("title first", [("TIT2", P.text_frame("t")), ("APIC", P.apic(cover))]),
                             ("picture first", [("APIC", P.apic(cover)), ("TIT2", P.text_frame("t" * 200))])):
            for plain in (False, True):
                with self.subTest(name, plain=plain):
                    said_, greys = decode(f"v24-{name}-{plain}", P.id3(frames, version=4, plain_sizes=plain,
                                                                       padding=64), "song")
                    self.assertTrue(said_.startswith("ART png 96x96"), said_)
                    self.assert_like(greys, source)

    def test_a_jpeg_cut_off_or_without_its_end_marker_is_broken_not_art(self):
        source = P.gradient(64, 64)
        whole = P.jpeg(source)
        for name, data in (("half", whole[:len(whole) // 2]), ("no-eoi", whole[:-2]),
                           ("restarts-half", P.jpeg(source, restart=2)[:len(whole) // 2])):
            with self.subTest(name):
                self.assertEqual(harness("decode", put(f"cut-{name}.jpg", data)).strip(), "SKIP jpeg BROKEN")
        # Whole, and whole with bytes after its end, as a tag's frame may hold, it is art.
        for name, data in (("whole", whole), ("padded", whole + bytes(16))):
            with self.subTest(name):
                said_, greys = decode(f"cut-{name}.jpg", data)
                self.assertTrue(said_.startswith("ART jpeg"), said_)
                self.assert_like(greys, source, ycbcr=True)

    def test_a_jpeg_of_separate_scans_ending_in_its_end_marker_is_art(self):
        # The luminance's scan, then the chrominance's: the decoder stops after the first, and the end marker is
        # the file's last.
        source = P.gradient(48, 48)
        data = P.jpeg(source, separate=True)
        self.assertEqual(data.count(b"\xff\xda"), 3)
        said_, greys = decode("one-scan.jpg", data)
        self.assertTrue(said_.startswith("ART"), said_)
        self.assert_like(greys, source, ycbcr=True)

    def test_a_white_png_decoded_at_an_eighth_stays_white(self):
        rows = b"".join(b"\0" + b"\xff" * 3200 for _ in range(3200))
        ihdr = struct.pack(">IIBBBBB", 3200, 3200, 8, 0, 0, 0, 0)
        png = (b"\x89PNG\r\n\x1a\n" + P._chunk(b"IHDR", ihdr) + P._chunk(b"IDAT", zlib.compress(rows, 9))
               + P._chunk(b"IEND", b""))
        said_, greys = decode("white-3200.png", png)
        self.assertEqual(said_, "ART png 3200x3200 1/8")
        self.assertEqual(sum(g != 255 for row in greys for g in row), 0)

    def test_pngs_at_a_half_and_a_quarter_are_as_light_as_the_source(self):
        for side, scale in ((1000, 2), (2000, 4)):
            with self.subTest(side):
                source = [[200 if (x // 50 + y // 50) % 2 else 240 for x in range(side)] for y in range(side)]
                said_, greys = decode(f"light-{side}.png", P.png(source, colour="grey"))
                self.assertEqual(said_, f"ART png {side}x{side} 1/{scale}")
                self.assert_like(greys, source)

    def test_transparent_png_areas_come_out_white(self):
        half = [[(0, 0, 0, 0 if x < 32 else 255) for x in range(64)] for y in range(64)]
        grey_alpha = [[(0, 0 if y < 32 else 255) for x in range(64)] for y in range(64)]
        palette = [[x // 16 for x in range(64)] for y in range(64)]
        trns = P.png(palette, colour="palette", palette=[(0, 0, 0)] * 4)
        at = trns.index(b"IDAT") - 4
        trns = trns[:at] + P._chunk(b"tRNS", bytes([0, 85, 170, 255])) + trns[at:]
        cases = (("rgba", P.png(half, colour="rgba"), half),
                 ("rgba16", P.png(half, colour="rgba", depth=16), half),
                 ("grey-alpha", P.png(grey_alpha, colour="grey-alpha"), grey_alpha),
                 ("palette-trns", trns, [[(0, 0, 0, (0, 85, 170, 255)[x // 16]) for x in range(64)]
                                         for y in range(64)]))
        for name, data, source in cases:
            with self.subTest(name):
                said_, greys = decode(f"alpha-{name}.png", data)
                self.assertTrue(said_.startswith("ART png"), said_)
                self.assert_like(greys, source)

    def test_an_rgb_jpeg_is_greyed_from_its_colours(self):
        source = [[(255, 0, 0) if x < 32 else (0, 0, 255) for x in range(64)] for y in range(64)]
        for name, data in (("adobe", P.jpeg(source, mode="rgb")),
                           ("ids", P.jpeg(source, mode="rgb").replace(b"\xff\xee\x00\x0eAdobe", b"\xff\xee\x00\x0eXdobe"))):
            with self.subTest(name):
                said_, greys = decode(f"rgb-{name}.jpg", data)
                self.assertTrue(said_.startswith("ART jpeg"), said_)
                self.assert_like(greys, source)

    def test_a_short_write_to_update_tmp_fails_that_album_and_shifts_no_other(self):
        black, white = P.flat(64, 64, (0, 0, 0)), P.flat(64, 64, (255, 255, 255))
        albums = {"A Black": [cover_song((0, 0, 0))], "B White": [cover_song((255, 255, 255))],
                  "C Black": [cover_song((0, 0, 0))]}
        printed, after = run_update(make_volume("short-write", albums), "--short-write",
                                    "RainbOS/art/update.tmp=1")
        art = P.read_covers((after / "RainbOS/art/covers.bin").read_bytes())
        self.assertNotIn(P.key("A Black", ARTIST), art, "skipped, so a later run can make it")
        for album, source in (("B White", white), ("C Black", black)):
            self.assert_like(P.shades_to_greys(art[P.key(album, ARTIST)]), source)
        self.assertIn("Could not read 1.", said(printed)[0])


def progressive(data):
    """The same JPEG marked progressive, which the player leaves to the installer."""
    return data.replace(b"\xff\xc0", b"\xff\xc2", 1)


class FindingEveryCover(unittest.TestCase):
    """Ticket 0156: an album gets art if any of its songs holds a cover the player can read, and every run moves on."""

    good = P.gradient(64, 64)

    def art(self, after, album):
        return P.read_covers((after / "RainbOS/art/covers.bin").read_bytes()).get(P.key(album, ARTIST), "missing")

    def assert_like(self, picture, source, ycbcr=False):
        self.assertIsInstance(picture, bytes)
        ours, want = P.block_means(P.shades_to_greys(picture)), P.expected_means(source, ycbcr=ycbcr)
        diffs = [abs(a - b) for a, b in zip(ours, want)]
        self.assertLessEqual(sum(diffs) / len(diffs), MEAN_TOLERANCE)
        self.assertLessEqual(max(diffs), MAX_TOLERANCE)

    def test_every_picture_in_a_file_is_tried_front_cover_first_until_one_decodes(self):
        good_png, good_jpeg = P.png(self.good), P.jpeg(self.good)
        other = P.png(P.flat(64, 64, (0, 0, 0)))
        songs = {
            "Broken Front": P.id3([("APIC", P.apic(good_jpeg[:900])), ("APIC", P.apic(good_png, kind=0))]),
            "Link Front": P.id3([("APIC", P.apic(b"http://example.com/cover.jpg", mime="-->")),
                                 ("APIC", P.apic(good_png, kind=4))]),
            "Front Later": P.id3([("APIC", P.apic(other, kind=0)), ("APIC", P.apic(good_png, kind=3))], version=4),
            "Bmp Then Jpeg": P.m4a([(b"BM" + bytes(200), 27), (good_jpeg, 13)]),
            "Progressive Then Png": P.id3([("APIC", P.apic(progressive(good_jpeg))),
                                           ("APIC", P.apic(good_png, kind=0))]),
        }
        printed, after = run_update(make_volume("every-picture", {k: [v] for k, v in songs.items()}))
        for album in songs:
            with self.subTest(album):
                self.assert_like(self.art(after, album), self.good, ycbcr=album == "Bmp Then Jpeg")

    def test_a_long_description_is_read_past(self):
        cover = P.png(self.good)
        songs = {"Long Latin": P.id3([("APIC", P.apic(cover, description="d" * 300))]),
                 "Long Unicode": P.id3([("APIC", P.apic(cover, description="\u00e9" * 400, encoding=1))], version=4),
                 "Long Utf8": P.id3([("APIC", P.apic(cover, description="x" * 1500, encoding=3))], version=4)}
        printed, after = run_update(make_volume("long-description", {k: [v] for k, v in songs.items()}))
        for album in songs:
            with self.subTest(album):
                self.assert_like(self.art(after, album), self.good)

    def test_an_album_whose_first_songs_lack_art_takes_a_later_song_s(self):
        albums = {"Fourth Song": [PLAIN_SONG] * 3 + [P.id3([("APIC", P.apic(P.png(self.good)))])],
                  "Twentieth Song": [PLAIN_SONG] * 19 + [P.id3([("APIC", P.apic(P.png(self.good)))])],
                  "No Song": [PLAIN_SONG] * 6}
        printed, after = run_update(make_volume("later-song", albums))
        self.assert_like(self.art(after, "Fourth Song"), self.good)
        self.assert_like(self.art(after, "Twentieth Song"), self.good)
        self.assertIsNone(self.art(after, "No Song"))

    def test_skipped_albums_are_remembered_so_later_albums_get_their_turn_in_one_run(self):
        skip = P.id3([("APIC", P.apic(progressive(P.jpeg(P.gradient(16, 16)))))])
        albums = {f"Skip {n:03}": [skip] for n in range(140)}
        albums.update({f"Late {n}": [P.id3([("APIC", P.apic(P.png(self.good)))])] for n in range(3)})
        printed, after = run_update(make_volume("remembered", albums))
        for n in range(3):
            self.assert_like(self.art(after, f"Late {n}"), self.good)
        art = P.read_covers((after / "RainbOS/art/covers.bin").read_bytes())
        self.assertEqual(len(art), 3, "the skipped albums get no entry")
        self.assertIn("album-art: Update Album Art: 3 added, 0 without art, 140 skipped, of 143 new albums;", printed)
        self.assertEqual(said(printed), ["143 new albums. Added art for 3. Could not read 140, which the installer "
                                         "on a Mac reads."])

    def test_albums_past_a_full_track_list_are_made_in_a_later_batch(self):
        albums = {f"Album {n:03}": [cover_song()] * 8 for n in range(110)}
        printed, after = run_update(make_volume("full-pool", albums))
        art = P.read_covers((after / "RainbOS/art/covers.bin").read_bytes())
        self.assertEqual(len(art), 110)
        self.assertTrue(all(p is not None for p in art.values()))
        self.assertEqual(said(printed), ["110 new albums. Added art for 110."])

    def test_after_a_run_the_albums_with_art_are_counted_not_the_pictures(self):
        same = bytes([0x55]) * 576
        covers = P.covers_file({P.key("One", ARTIST): same, P.key("Two", ARTIST): same,
                                P.key("Three", ARTIST): bytes(576), P.key("None", ARTIST): None})
        albums = {"One": [PLAIN_SONG], "Two": [PLAIN_SONG], "Three": [PLAIN_SONG], "None": [PLAIN_SONG]}
        printed, after = run_update(make_volume("counts", albums, covers))
        self.assertEqual(said(printed), ["Every album is already checked. 3 have art. 1 has none."])

    def test_the_result_counts_each_kind_of_album(self):
        albums = {"Art": [cover_song()], "None": [PLAIN_SONG],
                  "Skip": [P.id3([("APIC", P.apic(progressive(P.jpeg(P.gradient(16, 16)))))])],
                  "Broken": [P.id3([("APIC", P.apic(P.jpeg(self.good)[:500]))])]}
        printed, after = run_update(make_volume("kinds", albums))
        self.assertIn("[Mac reads 1.]", printed)
        self.assertEqual(said(printed), ["4 new albums. Added art for 1. 1 has no art. Could not read 2; the installer "
                                         "on a Mac reads 1."])

    def test_pngs_of_one_two_and_four_bits_a_sample_make_art(self):
        source = P.gradient(64, 64, colour=False)
        for depth in (1, 2, 4):
            levels = (1 << depth) - 1
            grey = [[round(g * levels / 255) * 255 // levels for g in row] for row in source]
            palette = [(i * 255 // levels,) * 3 for i in range(levels + 1)]
            indexed = [[round(g * levels / 255) for g in row] for row in source]
            for name, data, want in (("grey", P.png(grey, colour="grey", depth=depth), grey),
                                     ("palette", P.png(indexed, colour="palette", depth=depth, palette=palette),
                                      grey)):
                with self.subTest(name, depth=depth):
                    said_, greys = decode(f"low-{name}-{depth}.png", data)
                    self.assertTrue(said_.startswith("ART png 64x64"), said_)
                    ours, expected = P.block_means(greys), P.expected_means(want)
                    diffs = [abs(a - b) for a, b in zip(ours, expected)]
                    self.assertLessEqual(sum(diffs) / len(diffs), MEAN_TOLERANCE)


def stripes(n, side=320):
    """A thumbnail whose album is told by the height of its black band, as the iOpenPod checks draw them."""
    return [[0 if y < side * (n + 1) // 6 else 255 for x in range(side)] for y in range(side)]


class IOpenPodThumbnails(unittest.TestCase):
    """Ticket 0157: songs synced by iOpenPod get their art from its thumbnails first."""

    def art(self, after, album):
        return P.read_covers((after / "RainbOS/art/covers.bin").read_bytes()).get(P.key(album, ARTIST), "missing")

    def assert_like(self, picture, source):
        self.assertIsInstance(picture, bytes)
        ours, want = P.block_means(P.shades_to_greys(picture)), P.expected_means(source)
        diffs = [abs(a - b) for a, b in zip(ours, want)]
        self.assertLessEqual(sum(diffs) / len(diffs), MEAN_TOLERANCE)
        self.assertLessEqual(max(diffs), MAX_TOLERANCE)

    def library(self, name, *run_options, **options):
        stale = P.id3([("APIC", P.apic(P.png(stripes(4, 64), colour="grey")))])
        albums = {"Stripped": [PLAIN_SONG, PLAIN_SONG], "Edited": [stale, stale],
                  "Second Song": [PLAIN_SONG, PLAIN_SONG], "Apple Synced": [cover_song((0, 0, 0))],
                  "No Art": [PLAIN_SONG]}
        thumbnails = {"Stripped": [stripes(0), stripes(0)], "Edited": [stripes(1), stripes(1)],
                      "Second Song": [None, stripes(2)]}
        return run_update(make_volume(name, albums, thumbnails=thumbnails, **options), *run_options)

    def check(self, after):
        self.assert_like(self.art(after, "Stripped"), stripes(0))
        self.assert_like(self.art(after, "Edited"), stripes(1))
        self.assert_like(self.art(after, "Second Song"), stripes(2))
        self.assert_like(self.art(after, "Apple Synced"), P.flat(8, 8, 0))
        self.assertIsNone(self.art(after, "No Art"))

    def test_thumbnails_come_first_and_embedded_covers_only_for_albums_without_one(self):
        printed, after = self.library("thumbnails")
        self.check(after)
        self.assertIn("album-art: Edited: 320 x 320 thumbnail at 1/1", printed)
        self.assertEqual(said(printed), ["5 new albums. Added art for 4. 1 has no art."])

    def test_on_hfs_plus_a_thumbnail_file_a_whole_number_of_blocks_long_is_read(self):
        # Ticket 0204: five 320-pixel thumbnails make 1,024,000 bytes, 250 blocks of 4,096, as iOpenPod's file was.
        printed, after = self.library("thumbnails-hfs", "--hfs")
        ithmb = WORK / "volumes/thumbnails-hfs/iPod_Control/Artwork/F1060_1.ithmb"
        self.assertEqual(ithmb.stat().st_size, 1024000)
        self.assertNotIn("is shorter than its thumbnail", printed)
        self.check(after)
        self.assertEqual(said(printed), ["5 new albums. Added art for 4. 1 has no art."])

    def test_the_mhit_s_image_id_links_a_track_to_its_thumbnail(self):
        printed, after = self.library("by-image", by_image=True)
        self.check(after)

    def test_a_thumbnail_that_will_not_read_falls_back_on_the_embedded_cover(self):
        volume = make_volume("short-ithmb", {"Edited": [cover_song((0, 0, 0))]},
                             thumbnails={"Edited": [stripes(1)]})
        ithmb = volume / "iPod_Control/Artwork/F1060_1.ithmb"
        ithmb.write_bytes(ithmb.read_bytes()[:1000])
        printed, after = run_update(volume)
        self.assertIn("is shorter than its thumbnail; trying its songs' covers", printed)
        self.assert_like(self.art(after, "Edited"), P.flat(8, 8, 0))

    def test_an_mhii_for_another_track_or_a_layout_that_is_not_rgb565_is_left_alone(self):
        volume = make_volume("others", {"Mine": [cover_song((0, 0, 0))]})
        art = volume / "iPod_Control/Artwork"
        art.mkdir(parents=True)
        # Another track's thumbnail, then this one's in a layout whose size is not RGB565's.
        (art / "ArtworkDB").write_bytes(P.artworkdb([(100, 0x9999, [(1060, 1, 0, 320, 320, 640)]),
                                                     (101, 0x1001, [(1060, 1, 204800, 320, 320, 320)])]))
        (art / "F1060_1.ithmb").write_bytes(P.rgb565(stripes(0)) * 2)
        printed, after = run_update(volume)
        self.assert_like(self.art(after, "Mine"), P.flat(8, 8, 0))

    def test_a_damaged_artworkdb_ends_its_reading(self):
        volume = make_volume("damaged-adb", {"Mine": [cover_song((0, 0, 0))]})
        art = volume / "iPod_Control/Artwork"
        art.mkdir(parents=True)
        adb = bytearray(P.artworkdb([(100, 0x1001, [(1060, 1, 0, 320, 320, 640)])]))
        # The first section's lengths zeroed, and its type not the images'.
        adb[0x84 + 4:0x84 + 12] = bytes(8)
        adb[0x84 + 12] = 2
        (art / "ArtworkDB").write_bytes(bytes(adb))
        printed, after = run_update(volume)
        self.assert_like(self.art(after, "Mine"), P.flat(8, 8, 0))

    def test_another_layout_is_read_when_there_is_no_f1060(self):
        volume = make_volume("f1017", {"Small": [PLAIN_SONG]})
        art = volume / "iPod_Control/Artwork"
        art.mkdir(parents=True)
        small = [[0 if y < 60 else 255 for x in range(140)] for y in range(140)]
        (art / "ArtworkDB").write_bytes(P.artworkdb([(100, 0x1001, [(1017, 1, 0, 140, 140, 280 + 8)])]))
        (art / "F1017_1.ithmb").write_bytes(P.rgb565(small, stride=288))
        printed, after = run_update(volume)
        self.assert_like(self.art(after, "Small"), small)


def padded_covers(entries, pictures):
    """OLD with filler albums, so the file holds this many entries and pictures, each filler's picture its own."""
    out = dict(OLD)
    for n in range(entries - len(OLD)):
        out[P.key(f"Filler {n}", ARTIST)] = bytes([n + 1]) * 576 if n < pictures - 1 else None
    return P.covers_file(out)


class FileSizesOnHfsPlus(unittest.TestCase):
    """Ticket 0204: on HFS+ a seek to the end of a file whose size is a whole number of blocks answers 1, not the
    position. Each case runs with the harness acting as FAT32 and as HFS+."""

    albums = KeepingTheArt.albums

    def assert_kept_and_added(self, after, old):
        new = P.read_covers((after / "RainbOS/art/covers.bin").read_bytes())
        for k, picture in P.read_covers(old).items():
            self.assertEqual(new.get(k, "missing"), picture)
        self.assertIsNotNone(new[P.key("New Art", ARTIST)])
        self.assertIsNone(new[P.key("New None", ARTIST)])
        self.assertEqual(len(new), len(P.read_covers(old)) + 2)

    def test_a_covers_bin_a_whole_number_of_blocks_long_is_whole_and_no_stale_covers_new_replaces_it(self):
        old = padded_covers(56, 13)
        self.assertEqual(len(old), 8192)
        stale = P.covers_file({P.key("Gone", ARTIST): OLD_PICTURE})
        for options in ((), ("--hfs",)):
            with self.subTest(options):
                volume = make_volume("blocks-old", self.albums, old, {"RainbOS/art/covers.new": stale})
                printed, after = run_update(volume, *options)
                self.assertIn("covers.new was made from another covers.bin", printed)
                self.assertEqual(said(printed), ["2 new albums. Added art for 1. 1 has no art."])
                self.assert_kept_and_added(after, old)
                self.assertEqual((after / "RainbOS/art/covers.new").read_bytes(), b"")

    def test_a_run_whose_covers_bin_comes_out_a_whole_number_of_blocks_long_writes_it(self):
        old = padded_covers(54, 12)
        for options in ((), ("--hfs",)):
            with self.subTest(options):
                printed, after = run_update(make_volume("blocks-new", self.albums, old), *options)
                self.assertEqual(len((after / "RainbOS/art/covers.bin").read_bytes()), 8192)
                self.assertEqual(said(printed), ["2 new albums. Added art for 1. 1 has no art."])
                self.assert_kept_and_added(after, old)
                self.assertEqual((after / "RainbOS/art/covers.new").read_bytes(), b"")

    def test_a_whole_covers_new_a_whole_number_of_blocks_long_is_copied_at_the_next_boot(self):
        old = padded_covers(54, 12)
        for options in ((), ("--hfs",)):
            with self.subTest(options):
                volume = make_volume("blocks-copy", self.albums, old)
                printed, after = run_update(volume, "--fail-open", "RainbOS/art/covers.bin=3:1:-12", *options)
                self.assertIn("could not copy covers.new over covers.bin", printed)
                self.assertEqual(len((after / "RainbOS/art/covers.new").read_bytes()), 8192)
                printed, again = run_update(after, "--runs", 0, *options)
                self.assertIn("finished copying covers.new over covers.bin", printed)
                self.assert_kept_and_added(again, old)

    def test_an_mp4_song_a_whole_number_of_blocks_long_gives_its_cover(self):
        song = P.m4a([(P.png(P.flat(64, 64, (0, 0, 0))), 14)])
        # A free atom at the end pads the file to two blocks.
        pad = 8192 - len(song)
        song += struct.pack(">I", pad) + b"free" + bytes(pad - 8)
        self.assertEqual(len(song), 8192)
        for options in ((), ("--hfs",)):
            with self.subTest(options):
                printed, after = run_update(make_volume("blocks-mp4", {"Mp4": [song]}), *options)
                self.assertEqual(said(printed), ["1 new album. Added art for 1."])

    def test_more_than_64_new_albums_all_get_art(self):
        # update.tmp holds 64 pictures in 36,864 bytes, nine blocks, so the 65th picture's seek lands on its end.
        greys = [(n * 73) % 256 for n in range(70)]
        albums = {f"Album {n:02}": [cover_song((g, g, g))] for n, g in enumerate(greys)}
        for options in ((), ("--hfs",)):
            with self.subTest(options):
                printed, after = run_update(make_volume("many", albums), *options)
                self.assertEqual(said(printed), ["70 new albums. Added art for 70."])
                art = P.read_covers((after / "RainbOS/art/covers.bin").read_bytes())
                for n, g in enumerate(greys):
                    picture = art.get(P.key(f"Album {n:02}", ARTIST))
                    self.assertIsInstance(picture, bytes, n)
                    ours = P.block_means(P.shades_to_greys(picture))
                    self.assertLessEqual(abs(sum(ours) / len(ours) - g), MEAN_TOLERANCE, n)


class WindowReads(unittest.TestCase):
    """Ticket 0282: the shared window refuses lengths and offsets that wrap or run past the file."""

    def test_a_window_read_of_more_than_the_window_or_that_wraps_is_refused(self):
        path = put("window/file.bin", bytes(range(256)) * 16)  # 4,096 bytes
        out = harness("window", path, "1024:1025", "0xfffffe00:1024", "4096:1", "0:16", "4080:16")
        self.assertEqual(out.splitlines(), [
            "window 1024 1025 null",
            "window 4294966784 1024 null",
            "window 4096 1 null",
            "window 0 16 ptr",
            "window 4080 16 ptr",
        ])

    def test_a_database_whose_string_offset_is_near_the_end_of_memory_is_refused_without_faulting(self):
        volume = make_volume("window-wrap", {"Wrap": [PLAIN_SONG]})
        db = volume / "iPod_Control/iTunes/iTunesDB"
        data = bytearray(db.read_bytes())
        mhit = data.index(b"mhit")
        # The mhit's mhod offset puts its string mhod at 0xfffffff0, where the string's non-zero length would be at
        # +0x1c; the offset and header length wrap past the end of memory. The parser refuses the track.
        head = (0xFFFFFFF0 - mhit) & 0xFFFFFFFF
        struct.pack_into("<III", data, mhit + 4, head, (head + 8) & 0xFFFFFFFF, 1)
        db.write_bytes(bytes(data))
        printed, after = run_update(volume)
        self.assertIn("Every album is already checked.", printed)
        self.assertIn("open files: 0", printed)

    def test_a_truncated_itunesdb_is_refused_without_touching_covers_bin(self):
        # Ticket 0283: an iTunesDB shorter than its mhbd total length is refused before scanning,
        # leaving covers.bin byte-for-byte unchanged and writing no covers.new.
        volume = make_volume("truncated-db", {"Kept": [cover_song((40, 40, 40))]})
        _, seeded = run_update(volume)
        covers_path = seeded / "RainbOS/art/covers.bin"
        before = covers_path.read_bytes()
        self.assertGreater(len(before), 32)
        new_path = seeded / "RainbOS/art/covers.new"
        if new_path.exists():
            new_path.unlink()
        db = seeded / "iPod_Control/iTunes/iTunesDB"
        raw = bytearray(db.read_bytes())
        declared = 11_986_543
        struct.pack_into("<I", raw, 8, declared)
        truncated = bytes(raw[:min(len(raw), 16384)])
        db.write_bytes(truncated)
        printed, after = run_update(seeded)
        self.assertIn(f"{len(truncated)}", printed)
        self.assertIn(f"{declared}", printed)
        self.assertEqual((after / "RainbOS/art/covers.bin").read_bytes(), before)
        self.assertFalse((after / "RainbOS/art/covers.new").exists())
        self.assertIn("open files: 0", printed)


if __name__ == "__main__":
    unittest.main(verbosity=2)
