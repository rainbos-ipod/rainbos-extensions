"""Gives a testlib disk image the names Quick Scroll must sort out, for test_quick_scroll.py.

    python3 oddnames.py disk.img

testlib's names are syllables with a capital letter, a few artists start with "The " and some names start with an
accented capital. This rewrites names in the image's iTunesDB in place, each to a name of the same length so that no
record moves: some titles, artists, albums and composers start with punctuation, a digit or "The ", and the genres,
twelve in testlib, become 40, so that Genres is long enough for letter jumps. The same name always becomes the same
new name, so an artist's tracks keep one artist.
"""

import struct
import sys

TITLE, ALBUM, ARTIST, GENRE, COMPOSER = 1, 3, 4, 5, 12
GENRES = 40
CHUNK = 1 << 20


def odd(name, salt):
    """A name of the same length that starts with punctuation, a digit or "The ", or the name itself, picked from
    the name so that the same name gets the same answer."""
    pick = (sum(map(ord, name)) + salt) % 9
    if pick == 0:
        return "#" + name[1:]
    if pick == 1:
        return "(" + name[1:]
    if pick == 2:
        return "4" + name[1:]
    if pick == 3 and len(name) >= 6:
        return "The " + name[4:]
    if pick == 4:
        return "'" + name[1:]
    return name


def genre(name, track):
    """One of GENRES genres for a track, as long as the genre testlib gave it."""
    k = (track // 7) % GENRES
    first = chr(ord("A") + k % 26)
    second = "e" if k < 26 else "o"
    return (first + second + "x" * len(name))[: len(name)]


def rewrite(db):
    """Rewrites the strings in an iTunesDB, a bytearray, in place. Returns the number of names changed."""
    assert db[:4] == b"mhbd"
    changed = 0
    at = struct.unpack_from("<I", db, 4)[0]
    while at < len(db):
        assert db[at:at + 4] == b"mhsd", db[at:at + 4]
        header, total, kind = struct.unpack_from("<III", db, at + 4)
        if kind == 1:
            changed += tracks(db, at + header)
        at += total
    return changed


def tracks(db, at):
    assert db[at:at + 4] == b"mhlt"
    count = struct.unpack_from("<I", db, at + 8)[0]
    at += struct.unpack_from("<I", db, at + 4)[0]
    changed = 0
    for track in range(count):
        assert db[at:at + 4] == b"mhit"
        header, total, mhods = struct.unpack_from("<III", db, at + 4)
        q = at + header
        for _ in range(mhods):
            assert db[q:q + 4] == b"mhod"
            length, kind = struct.unpack_from("<II", db, q + 8)
            if kind in (TITLE, ALBUM, ARTIST, GENRE, COMPOSER):
                size = struct.unpack_from("<I", db, q + 0x1c)[0]
                text = db[q + 0x28:q + 0x28 + size].decode("utf-16-le")
                new = genre(text, track) if kind == GENRE else odd(text, kind)
                assert len(new) == len(text)
                if new != text:
                    db[q + 0x28:q + 0x28 + size] = new.encode("utf-16-le")
                    changed += 1
            q += length
        at += total
    return changed


def patch_image(path):
    """Finds the iTunesDB in a testlib image, whose files are each contiguous, and rewrites it in place."""
    with open(path, "r+b") as f:
        offset = 0
        while True:
            chunk = f.read(CHUNK + 3)
            assert chunk, "no iTunesDB in the image"
            hit = chunk.find(b"mhbd")
            if hit >= 0:
                at = offset + hit
                break
            offset += CHUNK
            f.seek(offset)
        f.seek(at + 8)
        total = struct.unpack("<I", f.read(4))[0]
        f.seek(at)
        db = bytearray(f.read(total))
        changed = rewrite(db)
        f.seek(at)
        f.write(db)
    return changed


if __name__ == "__main__":
    for p in sys.argv[1:]:
        print(f"{p}: {patch_image(p)} names changed")
