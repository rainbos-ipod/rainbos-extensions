/* Update Album Art: a Settings item that makes the art for albums synced since covers.bin was written, on the
 * player, while the person waits on its screen. Ticket 0089.
 *
 * Choosing it opens a list that shows the progress and then the result. Nothing runs at any other time. The work
 * runs in slices of about SLICE_US from the interface task's event loop, so the screen keeps updating and Menu is
 * honoured between them:
 *
 * 1. Looking: it walks the iTunesDB's tracks and keeps every album and artist pair with no entry in covers.bin, with
 *    the first TRACKS_TRIED of its tracks, up to MAX_ALBUMS a run.
 * 2. Making: for each, it opens a track, finds the picture embedded in it (ID3v2 APIC or PIC, MP4 covr), decodes a
 *    baseline JPEG with jpeg.c or a PNG with png.c and appends the 576-byte picture to RainbOS\art\update.tmp. A track without a picture
 *    passes to the album's next track. An album none of whose tried tracks has a picture gets "no art"; one whose
 *    picture is a progressive JPEG, an interlaced PNG or anything else the decoders refuse is skipped, with no
 *    entry, so the installer or a later version can make it. The result counts these as "Could not read".
 * 3. Writing: when every album is done, or Menu stops the run, it writes the whole new file once, the old entries
 *    and the new merged in key order, the old pictures and then the new, to RainbOS\art\covers.new, and has
 *    album_art.c copy that over covers.bin. covers.bin is untouched until then, so a run cut short leaves it whole,
 *    and a copy cut short is finished at the next boot.
 *
 * Every buffer is static, but for the window and row png.c borrows from Apple's heap while a PNG decodes. */

#include <stdarg.h>

#include "album_art.h"

#define DB_PATH "iPod_Control\\iTunes\\iTunesDB"
#define SCRATCH_PATH "RainbOS\\art\\update.tmp"
#define LABEL "Update Album Art"
#define TITLE "Album Art"

#define MAX_ALBUMS 128
#define TRACKS_TRIED 3
#define SLICE_US 100000
/* Apple's open fails at times during playback, with -12, -19 or -1 (core/README.md), so an open is tried again at the
 * next events before the run gives up on the file. A failing open can take most of a second. */
#define OPEN_TRIES 5
/* The event loop also runs in other tasks; the work belongs to the interface task, the one rainbos_init runs in. */
#define SAME_TASK_BYTES 0x10000

/* iTunesDB: chunks with a tag, the header length at +4 and the total at +8; a string mhod's kind at +0x0c, its
 * length in bytes at +0x1c and its UTF-16LE units at +0x28. */
#define MHOD_PATH 2
#define MHOD_ALBUM 3
#define MHOD_ARTIST 4
#define STRING_AT 0x28
#define MAX_UNITS 255

enum { IDLE, LOOKING, MAKING, DONE };
enum { PENDING, ART, NOTHING, SKIPPED };

struct album {
    u32 hi, lo;
    u32 track[TRACKS_TRIED];
    u8 tracks, result, picture;
};

static struct album albums[MAX_ALBUMS];
static u32 nalbums, more_left;
static int state;
static u32 task_sp;
static int db_fd = -1, song_fd = -1, scratch_fd = -1;

/* Looking: the next mhit and how many are left; the last key and its album, or -1 when covers.bin has it. */
static u32 next_track, tracks_left, last_hi, last_lo;
static int last_album, have_last;

/* Making: the album and the track being tried, and what the tried tracks had. */
static u32 current, tried, saw_skip;
static int decoding, decoding_png, album_begun;
static u32 open_tries;
static const char *skip_reason;
static u32 added, without_art, skipped;
static u32 run_start, album_start, album_work, slice_mark;

static unsigned rows_dirty;
/* A slice is running; Menu during one, from a wait inside Apple's file layer, asks it to stop. */
static int busy, stop_asked;
static char rows[4][28];
static char album_name[44];
static char line[160];

static u32 stack_here(void)
{
    u32 sp;
    __asm__ volatile("mov %0, sp" : "=r"(sp));
    return sp;
}

/* ---- text ----------------------------------------------------------------------------------------------------- */

/* A tiny printf: %s and %u, into `out`, cut to `size`. */
COLD static void vformat(char *out, u32 size, const char *f, va_list ap)
{
    u32 o = 0;
    for (; *f && o + 1 < size; f++) {
        if (*f != '%') {
            out[o++] = *f;
            continue;
        }
        f++;
        if (*f == 's') {
            for (const char *t = va_arg(ap, const char *); *t && o + 1 < size; t++)
                out[o++] = *t;
        } else if (*f == 'u') {
            char d[10];
            u32 v = va_arg(ap, u32), k = 0;
            do {
                u32 q = udiv(v, 10);
                d[k++] = (char)('0' + v - q * 10);
                v = q;
            } while (v);
            while (k && o + 1 < size)
                out[o++] = d[--k];
        } else {
            break;
        }
    }
    out[o] = 0;
}

COLD static void say(const char *f, ...)
{
    va_list ap;
    va_start(ap, f);
    vformat(line, sizeof line, f, ap);
    va_end(ap);
    rb->log(line);
}

COLD static void row(u32 r, const char *f, ...)
{
    va_list ap;
    va_start(ap, f);
    vformat(rows[r], sizeof rows[r], f, ap);
    va_end(ap);
    rows_dirty |= 1u << r;
}

COLD static void show_counts(void)
{
    row(1, "Added %u", added);
    row(2, "No art %u", without_art);
    row(3, "Could not read %u", skipped);
}

/* UTF-16LE units to UTF-8, cut to fit. */
COLD static void utf8(char *out, u32 size, const u8 *units, u32 n)
{
    u32 o = 0;
    for (u32 i = 0; i < n; i++) {
        u32 u = units[2 * i] | units[2 * i + 1] << 8;
        if (u < 0x80 && o + 1 < size) {
            out[o++] = (char)u;
        } else if (u < 0x800 && o + 2 < size) {
            out[o++] = (char)(0xc0 | u >> 6);
            out[o++] = (char)(0x80 | (u & 0x3f));
        } else if (u >= 0x800 && o + 3 < size) {
            out[o++] = (char)(0xe0 | u >> 12);
            out[o++] = (char)(0x80 | ((u >> 6) & 0x3f));
            out[o++] = (char)(0x80 | (u & 0x3f));
        } else {
            break;
        }
    }
    out[o] = 0;
}

/* ---- the database --------------------------------------------------------------------------------------------- */

/* A track's string of `kind`: its offset in the database and its length in bytes. */
COLD static int track_string(u32 mhit, u32 kind, u32 *at, u32 *bytes)
{
    const u8 *h = window_get(mhit, 16);
    if (!h || le32(h) != 0x7469686d)
        return -1;
    u32 m = mhit + le32(h + 4), end = mhit + le32(h + 8), count = le32(h + 12);
    for (u32 i = 0; i < count && m < end; i++) {
        const u8 *d = window_get(m, STRING_AT);
        if (!d || le32(d) != 0x646f686d || le32(d + 8) == 0)
            return -1;
        if (le32(d + 12) == kind) {
            *at = m + STRING_AT;
            *bytes = le32(d + 0x1c);
            return 0;
        }
        m += le32(d + 8);
    }
    return -1;
}

COLD static int hash_string(u32 mhit, u32 kind, u32 *hi, u32 *lo)
{
    u32 at, bytes;
    if (track_string(mhit, kind, &at, &bytes))
        return -1;
    if (bytes > 2 * MAX_UNITS)
        bytes = 2 * MAX_UNITS;
    const u8 *s = window_get(at, bytes);
    if (!s)
        return -1;
    for (u32 i = 0; i < bytes; i++)
        fnv(hi, lo, s[i]);
    return (int)bytes;
}

/* A track's key, as the installer and Now Playing make it; -1 for a track with no album. */
COLD static int track_key(u32 mhit, u32 *hi, u32 *lo)
{
    *hi = FNV_HI;
    *lo = FNV_LO;
    if (hash_string(mhit, MHOD_ALBUM, hi, lo) <= 0)
        return -1;
    fnv(hi, lo, 0);
    fnv(hi, lo, 0);
    u32 at, bytes;
    if (!track_string(mhit, MHOD_ARTIST, &at, &bytes) && hash_string(mhit, MHOD_ARTIST, hi, lo) < 0)
        return -1;
    return 0;
}

/* The track list: the mhlt in the mhsd of type 1. */
COLD static int find_tracks(void)
{
    const u8 *h = window_get(0, 12);
    if (!h || le32(h) != 0x6462686d)
        return -1;
    u32 at = le32(h + 4), end = le32(h + 8);
    while (at < end) {
        const u8 *s = window_get(at, 16);
        if (!s || le32(s) != 0x6473686d || le32(s + 8) < le32(s + 4) || !le32(s + 4))
            return -1;
        if (le32(s + 12) == 1) {
            u32 list = at + le32(s + 4);
            const u8 *l = window_get(list, 12);
            if (!l || le32(l) != 0x746c686d)
                return -1;
            tracks_left = le32(l + 8);
            next_track = list + le32(l + 4);
            return 0;
        }
        at += le32(s + 8);
    }
    return -1;
}

/* One track while looking: notes its album if covers.bin has no entry for it. */
COLD static int look_at_track(void)
{
    u32 mhit = next_track, hi, lo, index;
    const u8 *h = window_get(mhit, 12);
    if (!h || le32(h) != 0x7469686d || le32(h + 8) < le32(h + 4))
        return -1;
    next_track += le32(h + 8);
    tracks_left--;
    if (track_key(mhit, &hi, &lo))
        return 0;
    int a = -1;
    if (have_last && hi == last_hi && lo == last_lo) {
        a = last_album;
    } else {
        for (u32 i = 0; i < nalbums && a < 0; i++)
            if (albums[i].hi == hi && albums[i].lo == lo)
                a = (int)i;
        if (a < 0) {
            int found = covers_fd < 0 ? 0 : covers_find(hi, lo, &index);
            if (found == 0) {
                if (nalbums == MAX_ALBUMS) {
                    more_left = 1;
                } else {
                    struct album *n = &albums[nalbums];
                    n->hi = hi;
                    n->lo = lo;
                    n->tracks = 0;
                    n->result = PENDING;
                    a = (int)nalbums++;
                }
            }
        }
        have_last = 1;
        last_hi = hi;
        last_lo = lo;
        last_album = a;
    }
    if (a >= 0 && albums[a].tracks < TRACKS_TRIED)
        albums[a].track[albums[a].tracks++] = mhit;
    return 0;
}

/* ---- the picture in a song ------------------------------------------------------------------------------------ */

static u32 syncsafe(const u8 *b)
{
    return (u32)(b[0] & 0x7f) << 21 | (u32)(b[1] & 0x7f) << 14 | (u32)(b[2] & 0x7f) << 7 | (b[3] & 0x7f);
}

static u32 be32(const u8 *b)
{
    return (u32)b[0] << 24 | (u32)b[1] << 16 | (u32)b[2] << 8 | b[3];
}

#define FOUND 1
#define NONE 0
#define REFUSED (-1)

/* An APIC body's picture: the data's offset and its kind of picture, or -1. */
COLD static int picture_in_frame(u32 body, u32 size, int v22, u32 *data, u32 *kind)
{
    u32 n = size < 256 ? size : 256, i = 1;
    const u8 *b = window_get(body, n);
    if (!b || n < 4)
        return -1;
    u32 encoding = b[0];
    if (v22) {
        i += 3;
    } else {
        while (i < n && b[i])
            i++;
        i++;
    }
    if (i >= n)
        return -1;
    *kind = b[i++];
    if (encoding == 1 || encoding == 2) {
        while (i + 1 < n && (b[i] || b[i + 1]))
            i += 2;
        i += 2;
    } else {
        while (i < n && b[i])
            i++;
        i++;
    }
    if (i > n)
        return -1;
    *data = body + i;
    return 0;
}

/* The front cover in an ID3v2 tag, or its first picture. */
COLD static int id3_picture(const u8 *h, u32 *at, u32 *end)
{
    u32 major = h[3], flags = h[5], tag_end = 10 + syncsafe(h + 6), pos = 10;
    int v22 = major == 2, found = NONE;
    if (major < 2 || major > 4)
        return NONE;
    if (flags & 0x80 && major < 4) {
        skip_reason = "an unsynchronised ID3 tag";
        return REFUSED;
    }
    if (flags & 0x40 && major >= 3) {
        const u8 *x = window_get(pos, 4);
        if (!x)
            return NONE;
        pos += major == 4 ? syncsafe(x) : 4 + be32(x);
    }
    u32 head = v22 ? 6 : 10;
    while (pos + head <= tag_end) {
        const u8 *f = window_get(pos, head);
        if (!f || !f[0])
            break;
        u32 size = v22 ? (u32)f[3] << 16 | (u32)f[4] << 8 | f[5] : major == 3 ? be32(f + 4) : syncsafe(f + 4);
        u32 fflags = v22 ? 0 : f[9], body = pos + head;
        int is_picture = v22 ? f[0] == 'P' && f[1] == 'I' && f[2] == 'C' : le32(f) == 0x43495041;
        if (body + size > tag_end)
            break;
        pos = body + size;
        if (!is_picture)
            continue;
        if ((major == 3 && fflags & 0xc0) || (major == 4 && fflags & 0x0c))
            continue;
        if (major == 4 && fflags & 0x02) {
            skip_reason = "an unsynchronised picture";
            found = found == FOUND ? FOUND : REFUSED;
            continue;
        }
        if (major == 4 && fflags & 0x01) {
            body += 4;
            size -= 4;
        }
        u32 data, kind;
        if (picture_in_frame(body, size, v22, &data, &kind))
            continue;
        if (found != FOUND || kind == 3) {
            *at = data;
            *end = body + size;
        }
        found = FOUND;
        if (kind == 3)
            break;
    }
    return found;
}

/* A child atom of `tag` within start to end: its body. */
COLD static int atom(u32 start, u32 end, u32 tag, u32 *body, u32 *body_end)
{
    u32 at = start;
    while (at + 8 <= end) {
        const u8 *h = window_get(at, 8);
        if (!h)
            return -1;
        u32 size = be32(h), type = le32(h + 4), b = at + 8;
        if (size == 1) {
            h = window_get(at, 16);
            if (!h || be32(h + 8))
                return -1;
            size = be32(h + 12);
            b += 8;
        } else if (size == 0) {
            size = end - at;
        }
        if (size < b - at || at + size > end || at + size < at)
            return -1;
        if (type == tag) {
            *body = b;
            *body_end = at + size;
            return 0;
        }
        at += size;
    }
    return -1;
}

COLD static int mp4_picture(u32 *at, u32 *end)
{
    int size = apple_seek(song_fd, 0, FROM_END);
    u32 s = 0, e = size > 0 ? (u32)size : 0;
    static const u32 path[] = {0x766f6f6d, 0x61746475, 0x6174656d, 0x74736c69, 0x72766f63, 0x61746164};
    for (u32 i = 0; i < sizeof path / sizeof path[0]; i++) {
        if (atom(s, e, path[i], &s, &e))
            return NONE;
        /* meta is a full box: a version and flags word before its children. */
        if (path[i] == 0x6174656d)
            s += 4;
    }
    /* data: a type word and a locale word, then the picture. */
    if (e < s + 8)
        return NONE;
    *at = s + 8;
    *end = e;
    return FOUND;
}

COLD static int song_picture(u32 *at, u32 *end)
{
    const u8 *h = window_get(0, 12);
    if (!h)
        return NONE;
    if (h[0] == 'I' && h[1] == 'D' && h[2] == '3')
        return id3_picture(h, at, end);
    if (le32(h + 4) == 0x70797466)
        return mp4_picture(at, end);
    return NONE;
}

/* ---- making the art ------------------------------------------------------------------------------------------- */

COLD static void close_song(void)
{
    if (song_fd >= 0)
        apple_close(song_fd);
    song_fd = -1;
    decoding = 0;
    png_stop();
}

/* Opens the album's next track and starts decoding its picture: 1, or 0 if there is none to decode, or TRY_AGAIN at
 * the next event when the song would not open. */
#define TRY_AGAIN 2
COLD static int start_track(struct album *a)
{
    u32 at, bytes, end;
    char path[128];
    window_use(db_fd);
    if (track_string(a->track[tried], MHOD_PATH, &at, &bytes))
        return 0;
    const u8 *s = window_get(at, bytes > 2 * 126 ? 2 * 126 : bytes);
    if (!s)
        return 0;
    /* ":iPod_Control:Music:F00:ABCD.mp3" to "iPod_Control\Music\F00\ABCD.mp3". */
    utf8(path, sizeof path, s + (s[0] == ':' && !s[1] ? 2 : 0), (bytes >> 1) - (s[0] == ':' && !s[1]));
    for (char *p = path; *p; p++)
        if (*p == ':')
            *p = '\\';
    song_fd = apple_open(apple_current_volume(), path, READ);
    if (song_fd < 0) {
        if (++open_tries < OPEN_TRIES)
            return TRY_AGAIN;
        say("album-art: could not open %s, error %u", path, (u32)-song_fd);
        skip_reason = "its song would not open";
        saw_skip = 1;
        return 0;
    }
    window_use(song_fd);
    int found = song_picture(&at, &end);
    if (found == REFUSED)
        saw_skip = 1;
    if (found != FOUND)
        return 0;
    const u8 *m = window_get(at, 8);
    decoding_png = m && m[0] == 0x89 && m[1] == 'P';
    if (!decoding_png && (!m || m[0] != 0xff || m[1] != 0xd8)) {
        skip_reason = "a picture that is neither a JPEG nor a PNG";
        saw_skip = 1;
        return 0;
    }
    int r = decoding_png ? png_start(at, end) : jpeg_start(at, end);
    if (r == JPEG_MORE)
        return 1;
    skip_reason = r == JPEG_PROGRESSIVE ? "a progressive JPEG"
                  : r == PNG_INTERLACED ? "an interlaced PNG"
                  : r == PNG_NO_MEMORY  ? "a PNG too large for the free memory"
                  : r == JPEG_UNSUPPORTED ? (decoding_png ? "a PNG it does not decode" : "a JPEG it does not decode")
                                          : (decoding_png ? "a broken PNG" : "a broken JPEG");
    saw_skip = 1;
    return 0;
}

COLD static void album_done(u32 result)
{
    struct album *a = &albums[current];
    u32 now = NOW_US();
    album_work += now - slice_mark;
    slice_mark = now;
    a->result = (u8)result;
    if (result == ART) {
        a->picture = (u8)added++;
        say("album-art: %s: %u x %u %s at 1/%u in %u ms of work, %u ms in all", album_name, jpeg_width,
            jpeg_height, decoding_png ? "PNG" : "JPEG", jpeg_scale, udiv(album_work, 1000), udiv(now - album_start, 1000));
    } else if (result == NOTHING) {
        without_art++;
        say("album-art: %s: no picture", album_name);
    } else {
        skipped++;
        say("album-art: %s: skipped, %s", album_name, skip_reason ? skip_reason : "a picture it cannot read");
    }
    show_counts();
    current++;
    tried = 0;
    album_begun = 0;
}

COLD static void start_album(void)
{
    struct album *a = &albums[current];
    u32 at, bytes;
    album_name[0] = 0;
    window_use(db_fd);
    if (!track_string(a->track[0], MHOD_ALBUM, &at, &bytes)) {
        const u8 *s = window_get(at, bytes > 80 ? 80 : bytes);
        if (s)
            utf8(album_name, sizeof album_name, s, (bytes > 80 ? 80 : bytes) >> 1);
    }
    saw_skip = 0;
    skip_reason = 0;
    album_begun = 1;
    album_start = slice_mark = NOW_US();
    album_work = 0;
    row(0, "Album %u of %u", current + 1, nalbums);
}

static void finish(void);

/* Makes art until the counter passes `until`. */
COLD static void make_some(u32 until)
{
    while ((i32)(until - NOW_US()) > 0 && !stop_asked) {
        if (decoding) {
            int r = decoding_png ? png_step(until) : jpeg_step(until);
            if (r == JPEG_MORE)
                return;
            if (r == JPEG_DONE) {
                close_song();
                jpeg_picture(window);
                window_use(-1);
                if (apple_write(scratch_fd, window, PICTURE_BYTES) == PICTURE_BYTES) {
                    album_done(ART);
                    continue;
                }
                skip_reason = "the picture could not be written";
            } else {
                skip_reason = decoding_png ? "a broken PNG" : "a broken JPEG";
            }
            saw_skip = 1;
            close_song();
            tried++;
            continue;
        }
        if (current == nalbums) {
            finish();
            return;
        }
        struct album *a = &albums[current];
        if (!album_begun)
            start_album();
        if (tried < a->tracks) {
            int r = start_track(a);
            if (r == TRY_AGAIN)
                return;
            open_tries = 0;
            if (r) {
                decoding = 1;
                continue;
            }
            close_song();
            tried++;
            continue;
        }
        album_done(saw_skip ? SKIPPED : NOTHING);
    }
}

COLD static void look_some(u32 until)
{
    if (db_fd < 0) {
        db_fd = apple_open(apple_current_volume(), DB_PATH, READ);
        if (db_fd < 0 && ++open_tries < OPEN_TRIES)
            return;
        window_use(db_fd);
        if (db_fd < 0 || find_tracks()) {
            say("album-art: could not read the iTunesDB, error %u", db_fd < 0 ? (u32)-db_fd : 0);
            finish();
            row(0, "No music database");
            return;
        }
    }
    window_use(db_fd);
    while (tracks_left && (i32)(until - NOW_US()) > 0 && !stop_asked)
        if (look_at_track()) {
            tracks_left = 0;
            rb->log("album-art: the iTunesDB ends inside a track; looked no further");
        }
    if (tracks_left)
        return;
    if (!nalbums) {
        finish();
        return;
    }
    scratch_fd = apple_open(apple_current_volume(), SCRATCH_PATH, WRITE);
    if (scratch_fd < 0) {
        rb->log("album-art: could not write RainbOS\\art\\update.tmp");
        finish();
        row(0, "Cannot write the art");
        return;
    }
    state = MAKING;
    current = tried = 0;
    album_begun = 0;
    row(0, "Album 1 of %u", nalbums);
}

/* ---- writing covers.bin --------------------------------------------------------------------------------------- */

static u32 staged;
static int out_fd, write_failed;

COLD static void out_flush(void)
{
    u8 *buf = (u8 *)jpeg_sums;
    if (staged && apple_write(out_fd, buf, staged) != (int)staged)
        write_failed = 1;
    staged = 0;
}

COLD static void out_put(const u8 *b, u32 n)
{
    u8 *buf = (u8 *)jpeg_sums;
    for (u32 i = 0; i < n; i++) {
        buf[staged++] = b[i];
        if (staged == sizeof jpeg_sums)
            out_flush();
    }
}

COLD static void out_entry(u32 hi, u32 lo, u32 index)
{
    u8 e[ENTRY_BYTES];
    put_le32(e, lo);
    put_le32(e + 4, hi);
    put_le32(e + 8, index);
    out_put(e, sizeof e);
}

/* Copies `bytes` from offset `from` of a file to the new file, through the window. */
COLD static void out_copy(int fd, u32 from, u32 bytes)
{
    window_use(fd);
    while (bytes && !write_failed) {
        u32 n = bytes < WINDOW_BYTES / 2 ? bytes : WINDOW_BYTES / 2;
        const u8 *p = window_get(from, n);
        if (!p) {
            write_failed = 1;
            return;
        }
        out_put(p, n);
        from += n;
        bytes -= n;
    }
}

static int before(const struct album *a, u32 hi, u32 lo)
{
    return a->hi < hi || (a->hi == hi && a->lo < lo);
}

COLD static int write_covers(void)
{
    u32 fresh = 0;
    /* The finished albums with an entry to add first, in key order. */
    for (u32 i = 0; i < nalbums; i++)
        if (albums[i].result == ART || albums[i].result == NOTHING)
            albums[fresh++] = albums[i];
    for (u32 i = 1; i < fresh; i++) {
        struct album a = albums[i];
        u32 j = i;
        for (; j > 0 && before(&a, albums[j - 1].hi, albums[j - 1].lo); j--)
            albums[j] = albums[j - 1];
        albums[j] = a;
    }
    u32 old_entries = covers_fd >= 0 ? covers_entries : 0, old_pictures = covers_fd >= 0 ? covers_pictures : 0;
    u32 entries = old_entries + fresh, pictures = old_pictures + added;
    u8 h[HEADER_BYTES];
    for (u32 i = 0; i < HEADER_BYTES; i++)
        h[i] = 0;
    put_le32(h, MAGIC);
    h[4] = VERSION;
    h[6] = SIDE;
    h[8] = ROWBYTES;
    h[10] = 2;
    put_le32(h + 12, entries);
    put_le32(h + 16, HEADER_BYTES);
    put_le32(h + 20, pictures);
    put_le32(h + 24, HEADER_BYTES + entries * ENTRY_BYTES);

    out_fd = apple_open(apple_current_volume(), NEW_PATH, WRITE);
    if (out_fd < 0)
        return -1;
    staged = 0;
    write_failed = 0;
    out_put(h, sizeof h);
    u32 k = 0;
    if (covers_fd >= 0)
        window_use(covers_fd);
    for (u32 i = 0; i < old_entries && !write_failed; i++) {
        const u8 *e = window_get(HEADER_BYTES + i * ENTRY_BYTES, ENTRY_BYTES);
        if (!e) {
            write_failed = 1;
            break;
        }
        u32 lo = le32(e), hi = le32(e + 4), index = le32(e + 8);
        for (; k < fresh && before(&albums[k], hi, lo); k++)
            out_entry(albums[k].hi, albums[k].lo,
                      albums[k].result == ART ? old_pictures + albums[k].picture : NO_ART);
        out_entry(hi, lo, index);
    }
    for (; k < fresh; k++)
        out_entry(albums[k].hi, albums[k].lo, albums[k].result == ART ? old_pictures + albums[k].picture : NO_ART);
    if (old_pictures)
        out_copy(covers_fd, covers_picture_at, old_pictures * PICTURE_BYTES);
    if (added) {
        apple_close(scratch_fd);
        scratch_fd = apple_open(apple_current_volume(), SCRATCH_PATH, READ);
        if (scratch_fd < 0)
            write_failed = 1;
        else
            out_copy(scratch_fd, 0, added * PICTURE_BYTES);
    }
    out_flush();
    apple_close(out_fd);
    if (write_failed) {
        /* Empty covers.new, so nothing copies it. */
        out_fd = apple_open(apple_current_volume(), NEW_PATH, WRITE);
        if (out_fd >= 0)
            apple_close(out_fd);
        return -1;
    }
    /* covers_open finds covers.new whole and copies it over covers.bin, as at a boot after a copy cut short. */
    return covers_open();
}

/* Ends the run: writes what it finished, at the end or when Menu stops it. */
COLD static void finish(void)
{
    u32 start = NOW_US();
    int wrote = 0, failed = 0;
    close_song();
    if (added || without_art) {
        failed = write_covers() != 0;
        wrote = !failed;
    }
    if (scratch_fd >= 0)
        apple_close(scratch_fd);
    scratch_fd = -1;
    if (added) {
        /* Empty the scratch file. */
        int f = apple_open(apple_current_volume(), SCRATCH_PATH, WRITE);
        if (f >= 0)
            apple_close(f);
    }
    if (db_fd >= 0)
        apple_close(db_fd);
    db_fd = -1;
    covers_changed();
    state = DONE;
    u32 now = NOW_US();
    say("album-art: Update Album Art: %u added, %u without art, %u skipped, of %u new albums%s; %u ms%s%u%s",
        added, without_art, skipped, nalbums, more_left ? " and more" : "", udiv(now - run_start, 1000),
        wrote ? ", covers.bin written in " : failed ? ", covers.bin NOT written" : "", wrote ? udiv(now - start, 1000) : 0,
        wrote ? " ms" : "");
    if (failed)
        row(0, "Could not write the art");
    else if (!nalbums)
        row(0, "No new albums");
    else
        row(0, more_left ? "Done; run again" : "Done");
    show_counts();
}

/* ---- the list and the event loop ------------------------------------------------------------------------------ */

static const char *row_text(unsigned row)
{
    return rows[row];
}

/* Menu, or any other way out: stop and keep what is finished. */
static void closed(void)
{
    if (busy)
        stop_asked = 1;
    else if (state == LOOKING || state == MAKING)
        finish();
    rows_dirty = 0;
}

static struct rainbos_list list = {0, 4, row_text, 0, closed};

COLD static int start(u32 receiver, u32 nargs, u32 *argv, u32 *result)
{
    (void)receiver, (void)nargs, (void)argv, (void)result;
    nalbums = more_left = added = without_art = skipped = 0;
    have_last = 0;
    decoding = 0;
    stop_asked = 0;
    run_start = NOW_US();
    row(0, "Looking for albums");
    show_counts();
    state = LOOKING;
    open_tries = 0;
    rb->open_list(&list);
    return 1;
}

/* Every event the interface task receives, several times a second: a slice of the work, then the rows it changed. */
void on_event(u32 *r)
{
    (void)r;
    if ((state != LOOKING && state != MAKING) || busy)
        return;
    u32 sp = stack_here();
    if (sp > task_sp + SAME_TASK_BYTES || sp + SAME_TASK_BYTES < task_sp)
        return;
    /* Should a wait inside Apple's file layer run the event loop again, the slice is not entered twice. */
    busy = 1;
    u32 until = NOW_US() + SLICE_US;
    slice_mark = NOW_US();
    if (state == LOOKING)
        look_some(until);
    else
        make_some(until);
    if (stop_asked && (state == LOOKING || state == MAKING))
        finish();
    if (state == MAKING)
        album_work += NOW_US() - slice_mark;
    for (u32 row = 1; row < 4; row++)
        if (rows_dirty & (1u << row))
            rb->redraw_row(row);
    /* Redrawing a row highlights it; the status row takes the highlight back. */
    if (rows_dirty)
        rb->redraw_row(0);
    rows_dirty = 0;
    busy = 0;
}

static unsigned no_value(void)
{
    return 0;
}

void update_init(const struct rainbos_api *api)
{
    task_sp = stack_here();
    unsigned id = api->register_function(start), label = api->register_string(LABEL);
    unsigned value = api->register_value(no_value);
    list.title = api->register_string(TITLE);
    if (!id || !label || !list.title || !value || api->add_setting(RAINBOS_SETTING_CONTRAST, RAINBOS_TAG_ID(id), label, value))
        api->log("album-art: no Update Album Art in Settings; the core's tables are full");
    else
        api->log("album-art: Update Album Art after Contrast in Settings");
}
