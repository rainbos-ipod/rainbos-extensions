#!/usr/bin/env python3
"""Chapters in a testlib disk, for the chapters extension's test (ticket 0136).

    chapter_disk.py m4b <in.m4b> <out.m4b> named|<count>
    chapter_disk.py disk <disk.img> <named.m4b> <many.m4b>

`m4b` adds a QuickTime chapter track to a `testlib m4b` book, as iTunes writes one: a `tref`/`chap` box in the audio
trak naming track 2, and a disabled `text` trak whose samples are the chapter titles, each a 16-bit length and the
text, UTF-8, or UTF-16BE after a byte order mark, followed by an `encd` box. The chapters are AAC_CHAPTERS for `named`, or `count`
equal ones named "Chapter 1" on.

`disk` rewrites the iTunesDB of a disk testlib built with `--tracks 10 --audio --seconds 600`, which gives MP3s of
600 s, and with the two books added at CHAPTER_TRACK_PATH and MANY_PATH. It adds a podcast playlist (an `mhsd` of
type 3, as iTunes 4.9 writes), with two shows:

- Rainbow Cast: "Chapter track", the first book (1 h, AAC_CHAPTERS); "Database chapters", the second song with a
  kind 17 chapter list (DB_CHAPTERS); "Many chapters", the second book (1 h, MANY equal chapters).
- Second Show: "No chapters", the fourth song.

The episodes carry what iTunes writes on an episode's track: the podcast flag (`+0xa7`, which makes 3.1.1 play it on
its podcast Now Playing, with the chapter's title at the first Select and the show notes at the second), skip when
shuffling, remember position, a release date and a short description (kind 14). The kind 17 list is
a `sean` of `chap` atoms, each its start in ms and a `name` atom of UTF-16BE, then a `hedr` whose data is 0 and 1, as
the development player's three lists are. Everything is generated; no Apple bytes go in.
"""
import struct
import sys
from pathlib import Path

HOUR_MS = 3600021
AAC_CHAPTERS = [(0, "Cold Open"), (450000, "Héllo Wörld"), (900000, "The Middle"),
                (1500000, "Sixteen-bit Title"), (2400000, "A Chapter Name Far Too Long to Fit in One Row"),
                (3000000, "Credits")]
# Chapter titles written as UTF-16BE, by index, as some tools write them.
UTF16_TITLES = {3}
DB_CHAPTERS = [(0, "Intro"), (120000, "Origin Story"), (240000, "Ünïcode Chapter"), (360000, "Research and Genre"),
               (480000, "Outro")]
MANY = 200
# Each episode's release date, 1 January 2026 in the database's seconds from 1904, as testlib writes for episodes.
RELEASED = 3850070400
CHAPTER_TRACK_PATH = "iPod_Control/Music/F40/CHAPTRK.m4b"
MANY_PATH = "iPod_Control/Music/F41/MANYCHAP.m4b"
# Episodes, in the order Apple's episode list shows them: (title, song index in the disk).
EPISODES = ["Chapter track", "Database chapters", "Many chapters"]


def many_chapters(total_ms=HOUR_MS, n=MANY):
    step = total_ms // n
    return [(i * step, f"Chapter {i + 1}") for i in range(n)]


def box(kind, body):
    return struct.pack(">I4s", 8 + len(body), kind) + body


def full(kind, version, flags, body):
    return box(kind, struct.pack(">I", version << 24 | flags) + body)


def find(b, path, off=0, end=None):
    end = len(b) if end is None else end
    while off < end:
        size, kind = struct.unpack(">I4s", b[off:off + 8])
        if kind == path[0]:
            return (off, size) if len(path) == 1 else find(b, path[1:], off + 8, off + size)
        off += size
    raise KeyError(path)


def sample(i, title):
    text = b"\xfe\xff" + title.encode("utf-16-be") if i in UTF16_TITLES else title.encode()
    return struct.pack(">H", len(text)) + text + struct.pack(">I4sI", 12, b"encd", 0x100)


def add_chapters(d, chapters, ts=1000):
    """The book d with a chapter track for chapters, [(start ms, title)], the first at 0."""
    ftyp_o, ftyp_s = find(d, [b"ftyp"])
    moov_o, moov_s = find(d, [b"moov"])
    mdat_o, mdat_s = find(d, [b"mdat"])
    mvhd_o, mvhd_s = find(d, [b"moov", b"mvhd"])
    trak_o, trak_s = find(d, [b"moov", b"trak"])
    mvhd = bytearray(d[mvhd_o:mvhd_o + mvhd_s])
    movie_scale, movie_len = struct.unpack(">II", mvhd[20:28])
    struct.pack_into(">I", mvhd, mvhd_s - 4, 3)
    trak = d[trak_o + 8:trak_o + trak_s]
    tkhd_size = struct.unpack(">I", trak[:4])[0]
    audio_body = trak[:tkhd_size] + box(b"tref", box(b"chap", struct.pack(">I", 2))) + trak[tkhd_size:]
    samples = [sample(i, t) for i, (_, t) in enumerate(chapters)]
    n = len(chapters)
    total_ms = movie_len * 1000 // movie_scale
    starts = [s * ts // 1000 for s, _ in chapters] + [total_ms * ts // 1000]
    deltas = [b - a for a, b in zip(starts, starts[1:])]

    def text_trak(text_offset):
        tkhd = struct.pack(">IIIII", 0, 0, 2, 0, total_ms) + bytes(8) + struct.pack(">HHHH", 0, 0, 0, 0)
        tkhd += struct.pack(">9I", 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000) + struct.pack(">II", 0, 0)
        mdhd = struct.pack(">IIII", 0, 0, ts, sum(deltas)) + struct.pack(">HH", 0x55c4, 0)
        hdlr = struct.pack(">I4s", 0, b"text") + bytes(12) + b"Chapters\0"
        tx3 = bytes(6) + struct.pack(">H", 1)
        tx3 += struct.pack(">IIHHH", 0, 0, 0, 0, 0) + bytes(16) + struct.pack(">HHBBHHH", 0, 0, 0, 0, 0, 0, 0) + b"\0"
        stsd = struct.pack(">I", 1) + box(b"text", tx3)
        stts = struct.pack(">I", n) + b"".join(struct.pack(">II", 1, x) for x in deltas)
        # Two chunks, so that a reader must follow stsc: the first holds one sample, the second the rest.
        first = len(samples[0])
        stsc = struct.pack(">IIII", 2, 1, 1, 1) + struct.pack(">III", 2, n - 1, 1) if n > 1 else \
            struct.pack(">IIII", 1, 1, 1, 1)
        stsz = struct.pack(">II", 0, n) + b"".join(struct.pack(">I", len(s)) for s in samples)
        stco = struct.pack(">III", 2, text_offset, text_offset + first) if n > 1 else struct.pack(">II", 1, text_offset)
        stbl = (full(b"stsd", 0, 0, stsd) + full(b"stts", 0, 0, stts) + full(b"stsc", 0, 0, stsc)
                + full(b"stsz", 0, 0, stsz) + full(b"stco", 0, 0, stco))
        dinf = box(b"dinf", full(b"dref", 0, 0, struct.pack(">I", 1) + full(b"url ", 0, 1, b"")))
        minf = box(b"minf", box(b"gmhd", full(b"gmin", 0, 0, struct.pack(">HHHHHH", 0x40, 0x8000, 0x8000, 0x8000, 0, 0)))
                   + dinf + box(b"stbl", stbl))
        mdia = box(b"mdia", full(b"mdhd", 0, 0, mdhd) + full(b"hdlr", 0, 0, hdlr) + minf)
        return box(b"trak", full(b"tkhd", 0, 0, tkhd) + mdia)

    def moov(shift, text_offset):
        body = bytearray(audio_body)
        o, _ = find(bytes(body), [b"mdia", b"minf", b"stbl", b"stco"])
        count = struct.unpack(">I", body[o + 12:o + 16])[0]
        for k in range(count):
            p = o + 16 + 4 * k
            struct.pack_into(">I", body, p, struct.unpack(">I", body[p:p + 4])[0] + shift)
        return box(b"moov", bytes(mvhd) + box(b"trak", bytes(body)) + text_trak(text_offset))

    head_len = ftyp_s + len(moov(0, 0))
    shift = head_len - moov_o - moov_s
    audio = d[mdat_o + 8:mdat_o + mdat_s]
    text_offset = head_len + 8 + len(audio)
    return d[ftyp_o:ftyp_o + ftyp_s] + moov(shift, text_offset) + box(b"mdat", audio + b"".join(samples))


# The iTunesDB.

u32 = lambda b, o: struct.unpack_from("<I", b, o)[0]


def parse(b, o):
    tag, hl = b[o:o + 4], u32(b, o + 4)
    if tag == b"mhod":
        return (tag, bytes(b[o:o + u32(b, o + 8)]), []), o + u32(b, o + 8)
    hdr = bytes(b[o:o + hl])
    kids, p = [], o + hl
    if tag in (b"mhlt", b"mhlp"):
        for _ in range(u32(b, o + 8)):
            k, p = parse(b, p)
            kids.append(k)
        return (tag, hdr, kids), p
    end = o + u32(b, o + 8)
    while p < end:
        k, p = parse(b, p)
        kids.append(k)
    return (tag, hdr, kids), end


def ser(node):
    tag, hdr, kids = node
    if tag == b"mhod":
        return hdr
    body, h = b"".join(ser(k) for k in kids), bytearray(hdr)
    if tag in (b"mhlt", b"mhlp"):
        struct.pack_into("<I", h, 8, len(kids))
    else:
        struct.pack_into("<I", h, 8, len(h) + len(body))
        if tag == b"mhyp":
            struct.pack_into("<I", h, 0x10, sum(1 for k in kids if k[0] == b"mhip"))
        if tag in (b"mhit", b"mhip", b"mhyp"):
            struct.pack_into("<I", h, 0xc, sum(1 for k in kids if k[0] == b"mhod"))
        if tag == b"mhbd":
            struct.pack_into("<I", h, 0x14, len(kids))
    return bytes(h) + body


def smhod(kind, text):
    body = text.encode("utf-16-le")
    return (b"mhod", struct.pack("<4sIII8xIIII", b"mhod", 0x18, 0x28 + len(body), kind, 1, len(body), 1, 0) + body, [])


def posmhod(p):
    return (b"mhod", struct.pack("<4sIII8xI16x", b"mhod", 0x18, 0x2c, 100, p), [])


def chapter_mhod(chapters):
    kids = b""
    for ms, name in chapters:
        nm = name.encode("utf-16-be")
        na = struct.pack(">I4sIIIH", 22 + len(nm), b"name", 1, 0, 0, len(nm) // 2) + nm
        kids += struct.pack(">I4sIII", 20 + len(na), b"chap", ms, 1, 0) + na
    kids += struct.pack(">I4sIIIII", 28, b"hedr", 1, 0, 0, 0, 1)
    sean = struct.pack(">I4sIII", 20 + len(kids), b"sean", 1, len(chapters) + 1, 0) + kids
    body = bytes(12) + sean
    return (b"mhod", struct.pack("<4sIII8x", b"mhod", 0x18, 24 + len(body), 17) + body, [])


def rewrite_disk(img):
    D = bytearray(Path(img).read_bytes())
    vol = next(lba for lba in range(0, 200000) if D[lba * 512 + 82:lba * 512 + 87] == b"FAT32") * 512
    bps, spc, rsv, nfat = struct.unpack_from("<HBHB", D, vol + 11)
    fatsz, cl = u32(D, vol + 36), bps * spc
    fat0 = vol + rsv * bps
    data0 = fat0 + nfat * fatsz * bps
    cpos = lambda c: data0 + (c - 2) * cl
    ent = D.find(b"ITUNESDB   ")
    first = struct.unpack_from("<H", D, ent + 20)[0] << 16 | struct.unpack_from("<H", D, ent + 26)[0]
    size, chain = u32(D, ent + 28), [first]
    while (n := u32(D, fat0 + 4 * chain[-1]) & 0x0FFFFFFF) < 0x0FFFFFF8:
        chain.append(n)
    old = b"".join(D[cpos(c):cpos(c) + cl] for c in chain)[:size]
    db, _ = parse(old, 0)
    tracks_sd = next(k for k in db[2] if u32(k[1], 12) == 1)
    pl_sd = next(k for k in db[2] if u32(k[1], 12) == 2)
    mhits = tracks_sd[2][0][2]
    ids = [u32(t[1], 0x10) for t in mhits]

    def set_track(i, title, path=None, book_bytes=None, extra=()):
        t = mhits[i]
        h, kids = bytearray(t[1]), list(t[2])
        if book_bytes is not None:
            struct.pack_into(">I", h, 0x18, struct.unpack(">I", b"M4A ")[0])
            h[0x1d] = 0
            struct.pack_into("<I", h, 0x28, HOUR_MS)
            struct.pack_into("<I", h, 0x3c, 22050 << 16)
            struct.pack_into("<I", h, 0x24, book_bytes)
        struct.pack_into("<I", h, 0x8c, RELEASED)
        h[0xa5] = 1
        h[0xa6] = 1
        h[0xa7] = 1
        struct.pack_into("<I", h, 0xd0, 4)
        kind = lambda k: u32(k[1], 12)
        for k, text in ((1, title), (2, path), (6, "AAC audio file" if book_bytes is not None else None)):
            if text is not None:
                kids = [smhod(k, text) if kind(m) == k else m for m in kids]
        kids.append(smhod(14, f"About {title}: a short description."))
        mhits[i] = (t[0], bytes(h), kids + list(extra))

    return D, (vol, fat0, fatsz, bps, nfat, cl, cpos, ent, chain), db, tracks_sd, pl_sd, ids, set_track


def disk(img, chapter_bytes, many_bytes):
    D, fs, db, tracks_sd, pl_sd, ids, set_track = rewrite_disk(img)
    vol, fat0, fatsz, bps, nfat, cl, cpos, ent, chain = fs
    colon = lambda p: ":" + p.replace("/", ":")
    set_track(0, EPISODES[0], colon(CHAPTER_TRACK_PATH), chapter_bytes)
    set_track(1, EPISODES[1], extra=[chapter_mhod(DB_CHAPTERS)])
    set_track(2, EPISODES[2], colon(MANY_PATH), many_bytes)
    set_track(3, "No chapters")

    def mhip(flag, gid, tid, gref, kids):
        return (b"mhip", struct.pack("<4sIIIHxxIIII40x", b"mhip", 0x4c, 0, 0, flag, gid, tid, 0x7c000000, gref), kids)

    hdr = bytearray(pl_sd[2][0][2][0][1])
    hdr[0x14] = 0
    struct.pack_into("<Q", hdr, 0x1c, 0x5241494E424F5750)
    struct.pack_into("<HH", hdr, 0x28, 1, 1)
    items = [smhod(1, "Podcasts"), mhip(0x100, 1001, 0, 0, [smhod(1, "Rainbow Cast")])]
    items += [mhip(0, 1002 + i, ids[i], 1001, [posmhod(i + 1)]) for i in range(3)]
    items += [mhip(0x100, 1010, 0, 0, [smhod(1, "Second Show")]), mhip(0, 1011, ids[3], 1010, [posmhod(4)])]
    sd3_hdr = bytearray(pl_sd[1])
    struct.pack_into("<I", sd3_hdr, 12, 3)
    mhlp = pl_sd[2][0]
    sd3 = (b"mhsd", bytes(sd3_hdr), [(b"mhlp", mhlp[1], list(mhlp[2]) + [(b"mhyp", bytes(hdr), items)])])
    db = (db[0], db[1], [tracks_sd, sd3, pl_sd] + [k for k in db[2] if u32(k[1], 12) not in (1, 2)])
    new = ser(db)
    need = (len(new) + cl - 1) // cl
    c = 3
    while len(chain) < need:
        while u32(D, fat0 + 4 * c) & 0x0FFFFFFF:
            c += 1
        chain.append(c)
        c += 1
    for k in range(nfat):
        base = fat0 + k * fatsz * bps
        for a, b in zip(chain, chain[1:] + [0x0FFFFFFF]):
            struct.pack_into("<I", D, base + 4 * a, b)
    for i, c in enumerate(chain):
        blk = new[i * cl:(i + 1) * cl]
        D[cpos(c):cpos(c) + len(blk)] = blk
    struct.pack_into("<I", D, ent + 28, len(new))
    Path(img).write_bytes(D)


def main():
    if sys.argv[1] == "m4b":
        src, dst, what = sys.argv[2:5]
        chapters = many_chapters(n=int(what)) if what.isdigit() else AAC_CHAPTERS
        Path(dst).write_bytes(add_chapters(Path(src).read_bytes(), chapters))
    elif sys.argv[1] == "disk":
        img = sys.argv[2]
        disk(img, *(Path(b).stat().st_size for b in sys.argv[3:5]))
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
