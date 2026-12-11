"""Test pictures and song tags for Album Art's tests, made from nothing: PNGs and baseline JPEGs of generated pixels,
ID3v2 tags and MP4 files that hold them, and the greys a correct decode of each gives.

A picture is a list of rows of pixels; a pixel is a grey, an (r, g, b) or an (r, g, b, a) tuple. Nothing here reads
or holds Apple's files."""

import math
import struct
import zlib

SIDE = 48


# ---- greys -----------------------------------------------------------------------------------------------------------

def grey(p, ycbcr=False):
    """A pixel's grey as the player weighs it: Rec. 709 in 256ths, transparency put on white; or for a YCbCr JPEG
    its luminance, Rec. 601, which the player decodes as the grey."""
    if isinstance(p, int):
        return p
    if ycbcr:
        return 0.299 * p[0] + 0.587 * p[1] + 0.114 * p[2]
    if len(p) == 2:
        g, a = p
        return (g * a + 255 * (255 - a) + 127) // 255
    r, g, b = p[:3]
    v = (54 * r + 183 * g + 19 * b + 128) >> 8
    if len(p) == 4:
        v = (v * p[3] + 255 * (255 - p[3]) + 127) // 255
    return v


def block_means(rows, block=8):
    """The means of block x block cells of a 48 x 48 grey picture."""
    return [sum(rows[by * block + y][bx * block + x] for y in range(block) for x in range(block)) / block ** 2
            for by in range(SIDE // block) for bx in range(SIDE // block)]


def expected_means(picture, block=8, ycbcr=False):
    """The block means a correct decode gives: the picture's centred square as 48 x 48 greys, each the mean of the
    pixels it covers, or the pixel under it when the square is smaller, then averaged over the blocks."""
    h, w = len(picture), len(picture[0])
    side = min(w, h)
    x0, y0 = (w - side) // 2, (h - side) // 2
    cells = [[0.0] * SIDE for _ in range(SIDE)]
    for cy in range(SIDE):
        ys = range(cy * side // SIDE, max(cy * side // SIDE + 1, (cy + 1) * side // SIDE))
        for cx in range(SIDE):
            xs = range(cx * side // SIDE, max(cx * side // SIDE + 1, (cx + 1) * side // SIDE))
            cells[cy][cx] = sum(grey(picture[y0 + y][x0 + x], ycbcr) for y in ys for x in xs) / (len(ys) * len(xs))
    return block_means(cells, block)


def shades_to_greys(picture_bytes):
    """A 576-byte picture, four shades a byte, 0 white to 3 black, as rows of the greys the dither aims at."""
    return [[(3 - ((picture_bytes[y * 12 + x // 4] >> (6 - 2 * (x % 4))) & 3)) * 85 for x in range(SIDE)]
            for y in range(SIDE)]


# ---- pixels ----------------------------------------------------------------------------------------------------------

def gradient(w, h, colour=True, seed=1):
    """A picture with structure at every scale: a diagonal ramp, a dark disc and bars."""
    rows = []
    for y in range(h):
        row = []
        for x in range(w):
            u, v = x / max(1, w - 1), y / max(1, h - 1)
            g = int(255 * (0.15 + 0.7 * u * (1 - v) + 0.15 * v))
            if (u - 0.6) ** 2 + (v - 0.4) ** 2 < 0.04:
                g //= 4
            if int(u * 6) % 2 and v > 0.75:
                g = 255 - g
            if colour:
                row.append((min(255, g + 40) if u < 0.5 else g, g, max(0, g - 60 * (seed % 3))))
            else:
                row.append(g)
        rows.append(row)
    return rows


def flat(w, h, pixel):
    return [[pixel] * w for _ in range(h)]


# ---- PNG -------------------------------------------------------------------------------------------------------------

def _chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)


def png(picture, colour="rgb", depth=8, palette=None, interlace=False, filters=0, level=6):
    """A PNG of the picture: colour grey, grey-alpha, rgb, rgba or palette (pixels are indices into `palette`, a list
    of (r, g, b)), at `depth` bits; each row with filter `filters`, or the five in turn for "cycle"."""
    kind = {"grey": 0, "rgb": 2, "palette": 3, "grey-alpha": 4, "rgba": 6}[colour]
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[kind]
    h, w = len(picture), len(picture[0])

    def samples(p):
        if isinstance(p, int):
            p = (p,)
        assert len(p) == channels, (p, colour)
        return p

    def row_bytes(row):
        if depth >= 8:
            out = bytearray()
            for p in row:
                for s in samples(p):
                    out += struct.pack(">H", s * 257) if depth == 16 else bytes([s])
            return bytes(out)
        bits = []
        for p in row:
            for s in samples(p):
                v = s if kind == 3 else s >> (8 - depth)
                bits.append(v)
        out = bytearray()
        per = 8 // depth
        for i in range(0, len(bits), per):
            b = 0
            for k, v in enumerate(bits[i:i + per]):
                b |= v << (8 - depth * (k + 1))
            out.append(b)
        return bytes(out)

    bpp = max(1, channels * depth // 8)

    def filtered(rows):
        out, prev = bytearray(), None
        for n, raw in enumerate(rows):
            f = n % 5 if filters == "cycle" else filters
            up = prev or bytes(len(raw))
            line = bytearray()
            for i, x in enumerate(raw):
                a = raw[i - bpp] if i >= bpp else 0
                b = up[i]
                c = up[i - bpp] if i >= bpp else 0
                if f == 0:
                    pred = 0
                elif f == 1:
                    pred = a
                elif f == 2:
                    pred = b
                elif f == 3:
                    pred = (a + b) >> 1
                else:
                    p = a + b - c
                    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                    pred = a if pa <= pb and pa <= pc else b if pb <= pc else c
                line.append((x - pred) & 255)
            out += bytes([f]) + line
            prev = raw
        return bytes(out)

    if interlace:
        data = bytearray()
        for x0, y0, dx, dy in ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2),
                               (0, 1, 1, 2)):
            rows = [row_bytes(picture[y][x0::dx]) for y in range(y0, h, dy) if x0 < w]
            data += filtered(rows)
        raw = bytes(data)
    else:
        raw = filtered([row_bytes(r) for r in picture])
    out = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, kind, 0, 0, int(interlace)))
    if kind == 3:
        out += _chunk(b"PLTE", b"".join(bytes(c) for c in palette))
    return out + _chunk(b"IDAT", zlib.compress(raw, level)) + _chunk(b"IEND", b"")


# ---- JPEG ------------------------------------------------------------------------------------------------------------

_ZIGZAG = [0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6, 7, 14,
           21, 28, 35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51, 58, 59, 52, 45, 38, 31, 39, 46, 53,
           60, 61, 54, 47, 55, 62, 63]
_COS = [[(math.sqrt(0.5) if u == 0 else 1) * math.cos((2 * x + 1) * u * math.pi / 16) / 2 for x in range(8)]
        for u in range(8)]
# A code of its own rather than Annex K's: every DC category in 4 bits, every AC symbol in 8.
_DC_SYMBOLS = list(range(12))
_AC_SYMBOLS = [0x00, 0xf0] + [r << 4 | s for r in range(16) for s in range(1, 11)]


def _codes(symbols, length):
    return {s: (i, length) for i, s in enumerate(symbols)}


_DC_CODES, _AC_CODES = _codes(_DC_SYMBOLS, 4), _codes(_AC_SYMBOLS, 8)


def _fdct(block):
    tmp = [[sum(_COS[u][x] * block[y * 8 + x] for x in range(8)) for u in range(8)] for y in range(8)]
    return [sum(_COS[v][y] * tmp[y][u] for y in range(8)) for v in range(8) for u in range(8)]


class _Bits:
    def __init__(self):
        self.out, self.acc, self.n = bytearray(), 0, 0

    def put(self, value, length):
        for i in range(length - 1, -1, -1):
            self.acc = self.acc << 1 | (value >> i & 1)
            self.n += 1
            if self.n == 8:
                self.out.append(self.acc)
                if self.acc == 0xff:
                    self.out.append(0)
                self.acc, self.n = 0, 0

    def flush(self):
        while self.n:
            self.put(1, 1)


def _category(v):
    return 0 if v == 0 else abs(v).bit_length()


def jpeg(picture, mode="ycbcr", quant=2, restart=0, jfif=True, separate=False):
    """A baseline JPEG of the picture, every component at 1 x 1: mode grey (one component), ycbcr, or rgb (the
    samples as they are, with Adobe's marker saying so, transform 0); in one interleaved scan, or with separate
    a scan for each component."""
    h, w = len(picture), len(picture[0])

    def planes():
        if mode == "grey":
            return [[[grey(p) for p in row] for row in picture]]
        rgb = [[(p, p, p) if isinstance(p, int) else p[:3] for p in row] for row in picture]
        if mode == "rgb":
            return [[[p[c] for p in row] for row in rgb] for c in range(3)]
        y = [[0.299 * r + 0.587 * g + 0.114 * b for r, g, b in row] for row in rgb]
        cb = [[128 - 0.168736 * r - 0.331264 * g + 0.5 * b for r, g, b in row] for row in rgb]
        cr = [[128 + 0.5 * r - 0.418688 * g - 0.081312 * b for r, g, b in row] for row in rgb]
        return [y, cb, cr]

    comps = planes()
    n = len(comps)
    out = bytearray(b"\xff\xd8")
    if jfif and mode != "rgb":
        out += b"\xff\xe0" + struct.pack(">H5sBBBHHBB", 16, b"JFIF\0", 1, 1, 0, 1, 1, 0, 0)
    if mode == "rgb":
        out += b"\xff\xee" + struct.pack(">H5sHHHB", 14, b"Adobe", 100, 0, 0, 0)
    out += b"\xff\xdb" + struct.pack(">HB", 67, 0) + bytes([quant] * 64)
    ids = (ord("R"), ord("G"), ord("B")) if mode == "rgb" else (1, 2, 3)
    out += b"\xff\xc0" + struct.pack(">HBHHB", 8 + 3 * n, 8, h, w, n)
    for c in range(n):
        out += bytes([ids[c], 0x11, 0])
    for cls, symbols, length in ((0, _DC_SYMBOLS, 4), (1, _AC_SYMBOLS, 8)):
        counts = [0] * 16
        counts[length - 1] = len(symbols)
        out += b"\xff\xc4" + struct.pack(">HB", 19 + len(symbols), cls << 4) + bytes(counts) + bytes(symbols)
    if restart:
        out += b"\xff\xdd" + struct.pack(">HH", 4, restart)
    bw, bh = (w + 7) // 8, (h + 7) // 8

    def scan(members):
        head = b"\xff\xda" + struct.pack(">HB", 6 + 2 * len(members), len(members))
        for c in members:
            head += bytes([ids[c], 0])
        head += bytes([0, 63, 0])
        bits = _Bits()
        pred = [0] * n
        mcu = 0
        for by in range(bh):
            for bx in range(bw):
                if restart and mcu and mcu % restart == 0:
                    bits.flush()
                    bits.out += bytes([0xff, 0xd0 + (mcu // restart - 1) % 8])
                    pred = [0] * n
                mcu += 1
                for c in members:
                    _block(bits, comps[c], bx, by, w, h, quant, pred, c)
        bits.flush()
        return head + bits.out

    if separate:
        for c in range(n):
            out += scan([c])
    else:
        out += scan(list(range(n)))
    return bytes(out + b"\xff\xd9")


def _block(bits, plane, bx, by, w, h, quant, pred, c):
    block = [plane[min(h - 1, by * 8 + y)][min(w - 1, bx * 8 + x)] - 128 for y in range(8) for x in range(8)]
    coef = _fdct(block)
    q = [int(round(coef[_ZIGZAG[k]] / quant)) for k in range(64)]
    diff = q[0] - pred[c]
    pred[c] = q[0]
    s = _category(diff)
    bits.put(*_DC_CODES[s])
    if s:
        bits.put(diff if diff > 0 else diff + (1 << s) - 1, s)
    run = 0
    for k in range(1, 64):
        v = q[k]
        if v == 0:
            run += 1
            continue
        while run > 15:
            bits.put(*_AC_CODES[0xf0])
            run -= 16
        s = _category(v)
        if s > 10:
            raise ValueError("a coefficient too large for the AC code; raise quant")
        bits.put(*_AC_CODES[run << 4 | s])
        bits.put(v if v > 0 else v + (1 << s) - 1, s)
        run = 0
    if run:
        bits.put(*_AC_CODES[0x00])



def jpeg_size(data, w, h):
    """The same JPEG with the frame header's size changed."""
    at = data.index(b"\xff\xc0")
    return data[:at + 5] + struct.pack(">HH", h, w) + data[at + 9:]


# ---- tags ------------------------------------------------------------------------------------------------------------

def syncsafe(n):
    return bytes([(n >> 21) & 0x7f, (n >> 14) & 0x7f, (n >> 7) & 0x7f, n & 0x7f])


def apic(picture, kind=3, description="", encoding=0, mime="image/jpeg"):
    """An APIC frame's body."""
    if encoding in (1, 2):
        desc = (b"\xff\xfe" if encoding == 1 else b"") + description.encode("utf-16-le") + b"\0\0"
    else:
        desc = description.encode("latin-1") + b"\0"
    return bytes([encoding]) + mime.encode() + b"\0" + bytes([kind]) + desc + picture


def id3(frames, version=3, plain_sizes=False, padding=0, audio=b"\xff\xfb\x90\x00" * 64):
    """An MP3: an ID3v2.3 or 2.4 tag of (id, body) frames, then a little audio. A v2.4 tag with plain_sizes writes
    its frame sizes as plain integers, as iTunes once did, rather than syncsafe."""
    body = bytearray()
    for fid, data in frames:
        size = struct.pack(">I", len(data)) if version == 3 or plain_sizes else syncsafe(len(data))
        body += fid.encode() + size + b"\0\0" + data
    body += bytes(padding)
    return b"ID3" + bytes([version, 0, 0]) + syncsafe(len(body)) + bytes(body) + audio


def text_frame(text):
    return b"\x03" + text.encode("utf-8")


def _atom(kind, payload):
    return struct.pack(">I", 8 + len(payload)) + kind + payload


def m4a(pictures):
    """An MP4 holding each picture as a data atom in covr: (bytes, type) pairs, type 13 JPEG, 14 PNG, 27 BMP."""
    covr = _atom(b"covr", b"".join(_atom(b"data", struct.pack(">II", t, 0) + p) for p, t in pictures))
    ilst = _atom(b"ilst", covr)
    meta = _atom(b"meta", b"\0\0\0\0" + _atom(b"hdlr", bytes(8) + b"mdirappl" + bytes(13)) + ilst)
    moov = _atom(b"moov", _atom(b"udta", meta))
    return _atom(b"ftyp", b"M4A \0\0\0\0M4A mp42isom") + moov


# ---- the player's files ----------------------------------------------------------------------------------------------

def key(album, artist):
    """covers.bin's key: FNV-1a 64 over the album's UTF-16LE units, a zero unit and the artist's, each cut to 255."""
    h = 0xcbf29ce484222325
    for b in album.encode("utf-16-le")[:510] + b"\0\0" + artist.encode("utf-16-le")[:510]:
        h = ((h ^ b) * 0x100000001b3) & 0xffffffffffffffff
    return h


def _mhod(kind, text):
    units = text.encode("utf-16-le")
    return (b"mhod" + struct.pack("<IIIII", 0x18, 0x28 + len(units), kind, 0, 0)
            + struct.pack("<IIII", 1, len(units), 1, 0) + units)


def itunesdb(tracks, mhit_bytes=0x148):
    """A small iTunesDB as the player reads it: an mhsd of type 1 holding an mhlt of mhits, each (path, album,
    artist, dbid) and optionally an image ID, path as the database writes it, ":iPod_Control:Music:F00:A.mp3". The
    mhit's ID at +0x10 counts from 1, its database ID, a u64, is at +0x70, and an image ID at +0x160."""
    mhits = b""
    for n, (path, album, artist, dbid, *image_id) in enumerate(tracks):
        mhods = _mhod(2, path) + _mhod(3, album) + (_mhod(4, artist) if artist else b"")
        head = bytearray(mhit_bytes)
        head[0:4] = b"mhit"
        struct.pack_into("<IIII", head, 4, mhit_bytes, mhit_bytes + len(mhods), 3 if artist else 2, n + 1)
        struct.pack_into("<Q", head, 0x70, dbid)
        if image_id:
            struct.pack_into("<I", head, 0x160, image_id[0])
        mhits += bytes(head) + mhods
    mhlt = b"mhlt" + struct.pack("<II", 0x5c, len(tracks)) + bytes(0x5c - 12)
    body = mhlt + mhits
    mhsd = b"mhsd" + struct.pack("<III", 0x60, 0x60 + len(body), 1) + bytes(0x60 - 16) + body
    return b"mhbd" + struct.pack("<III", 0x68, 0x68 + len(mhsd), 1) + bytes(0x68 - 16) + mhsd


def covers_file(entries, version=2):
    """A covers.bin: entries maps keys to a 576-byte picture or None for no art. An identical picture is stored once,
    as the installer stores it."""
    keys = sorted(entries)
    pictures, index = [], []
    for k in keys:
        p = entries[k]
        if p is None:
            index.append(0xffffffff)
        else:
            if p not in pictures:
                pictures.append(p)
            index.append(pictures.index(p))
    head = b"RBA1" + struct.pack("<4H5I", version, 48, 12, 2, len(keys), 32, len(pictures), 32 + 12 * len(keys), 0)
    return (head + b"".join(struct.pack("<QI", k, i) for k, i in zip(keys, index)) + b"".join(pictures))


def read_covers(data):
    """covers.bin's entries: key to a 576-byte picture, or None for no art."""
    n, entries, pictures_at = struct.unpack_from("<I", data, 12)[0], 32, struct.unpack_from("<I", data, 24)[0]
    out = {}
    for i in range(n):
        k, index = struct.unpack_from("<QI", data, entries + 12 * i)
        out[k] = None if index == 0xffffffff else data[pictures_at + 576 * index:pictures_at + 576 * (index + 1)]
    return out


# ---- iOpenPod's thumbnails -------------------------------------------------------------------------------------------

def rgb565(picture, stride=None):
    """A picture as RGB565 little-endian rows of `stride` bytes, as an .ithmb holds a thumbnail."""
    out = bytearray()
    for row in picture:
        line = bytearray()
        for p in row:
            r, g, b = (p, p, p) if isinstance(p, int) else p[:3]
            line += struct.pack("<H", (r >> 3) << 11 | (g >> 2) << 5 | b >> 3)
        out += line.ljust(stride or len(line), b"\0")
    return bytes(out)


def _chunk_ad(tag, head_bytes, fields, children=b"", total=None):
    head = bytearray(head_bytes)
    head[0:4] = tag
    for at, fmt, value in fields:
        struct.pack_into(fmt, head, at, value)
    body = bytes(head) + children
    struct.pack_into("<I", head, 4, head_bytes)
    struct.pack_into("<I", head, 8, len(body) if total is None else total)
    return bytes(head) + children


def _string_mhod(kind, text):
    units = text.encode("utf-16-le")
    head = bytearray(0x18)
    head[0:4] = b"mhod"
    struct.pack_into("<IIH", head, 4, 0x18, 0x24 + len(units), kind)
    return bytes(head) + struct.pack("<III", len(units), 2, 0) + units


def artworkdb(images):
    """An ArtworkDB laid out as iOpenPod writes one for a player without native artwork (root value 2): images is a
    list of (image_id, dbid, thumbnails), each thumbnail (format, file number, offset, width, height, row bytes).
    Each mhii holds an mhod of type 2 for each thumbnail, its mhni naming its .ithmb in an mhod of type 3, then an
    mhod of type 6 as iOpenPod adds."""
    mhiis = b""
    for image_id, dbid, thumbs in images:
        children = b""
        for fmt, file, offset, w, h, stride in thumbs:
            name = _string_mhod(3, f":F{fmt}_{file}.ithmb")
            mhni = _chunk_ad(b"mhni", 0x4c, [(0x0c, "<I", 1), (0x10, "<I", fmt), (0x14, "<I", offset),
                                             (0x18, "<I", stride * h), (0x20, "<H", h), (0x22, "<H", w)], name)
            children += _chunk_ad(b"mhod", 0x18, [(0x0c, "<H", 2)], mhni)
        children += _chunk_ad(b"mhod", 0x18, [(0x0c, "<H", 6)], bytes(0x60))
        mhiis += _chunk_ad(b"mhii", 0x98, [(0x0c, "<I", len(thumbs) + 1), (0x10, "<I", image_id),
                                           (0x14, "<Q", dbid), (0x30, "<I", 750000)], children)
    mhli = _chunk_ad(b"mhli", 0x5c, [], total=len(images))
    formats = sorted({(t[0], t[5] * t[4]) for _, _, thumbs in images for t in thumbs})
    mhifs = b"".join(_chunk_ad(b"mhif", 0x7c, [(0x10, "<I", f), (0x14, "<I", size)]) for f, size in formats)
    sections = (_chunk_ad(b"mhsd", 0x60, [(0x0c, "<H", 1)], mhli + mhiis)
                + _chunk_ad(b"mhsd", 0x60, [(0x0c, "<H", 2)], _chunk_ad(b"mhla", 0x5c, [], total=0))
                + _chunk_ad(b"mhsd", 0x60, [(0x0c, "<H", 3)],
                            _chunk_ad(b"mhlf", 0x5c, [], total=len(formats)) + mhifs))
    return _chunk_ad(b"mhfd", 0x84, [(0x10, "<I", 2), (0x14, "<I", 3), (0x1c, "<I", 100 + len(images))], sections)
