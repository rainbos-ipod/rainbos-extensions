/* Update Album Art: a Settings item that makes the art for albums synced since covers.bin was written, on the
 * player, while the person waits on its screen. Ticket 0089.
 *
 * Choosing it opens a screen of text that shows the progress and then the result in sentences (ticket 0111). Nothing
 * runs at any other time. The work
 * runs in slices of about SLICE_US from the interface task's event loop, so the screen keeps updating and Menu is
 * honoured between them:
 *
 * 1. Looking: it walks the iTunesDB's tracks and keeps every album and artist pair with no entry in covers.bin, with
 *    its tracks, up to MAX_ALBUMS albums and POOL tracks a batch.
 * 2. Making: for each, it opens a track and tries each picture embedded in it (ID3v2 APIC or PIC, MP4 covr), front
 *    covers first, until one decodes: a baseline JPEG with jpeg.c or a PNG with png.c. The 576-byte picture goes to
 *    RainbOS\art\update.tmp. A track without one passes to the album's next track, until ALBUM_BUDGET_US of work
 *    (ticket 0156). An album none of whose tracks has a picture gets "no art"; one whose pictures are progressive
 *    JPEGs, interlaced PNGs or anything else the decoders refuse is skipped, with no entry, so the installer or a
 *    later version can make it. The result counts these as "Could not read". A skipped album is remembered for the
 *    run, so when a batch is full the run writes it and looks again for the albums after it.
 *    An album some of whose tracks have a thumbnail in ArtworkDB, as iOpenPod writes for a player without native
 *    artwork (F1060, 320 x 320 RGB565), takes the first of those rather than any embedded cover (ticket 0157).
 * 3. Writing: when every album is done, or Menu stops the run, it writes the whole new file once, the old entries
 *    and the new merged in key order, the old pictures and then the new, to RainbOS\art\covers.new, and has
 *    album_art.c copy that over covers.bin. covers.bin is untouched until then, so a run cut short leaves it whole,
 *    and a copy cut short is finished at the next boot.
 *
 * A computer taking the player over USB stops a run as it is (ticket 0126): disk mode waits for every file on the
 * volume to close, so the core's on_unmount closes them all and keeps nothing; the next run makes those albums again.
 *
 * Every buffer is static, but for the window and row png.c borrows from Apple's heap while a PNG decodes. */

#include <stdarg.h>

#include "album_art.h"

#define DB_PATH "iPod_Control\\iTunes\\iTunesDB"
#define SCRATCH_PATH "RainbOS\\art\\update.tmp"
#define ARTWORK_FOLDER "iPod_Control\\Artwork"
#define ARTWORK_DB ARTWORK_FOLDER "\\ArtworkDB"
#define TAG(a, b, c, d) ((u32)(a) | (u32)(b) << 8 | (u32)(c) << 16 | (u32)(d) << 24)
#define LABEL "Update Album Art"
#define TITLE "Album Art"

#define MAX_ALBUMS 128
/* The tracks a batch keeps for its albums, and the most work an album gets before its untried tracks are left. */
#define POOL 768
#define NO_TRACK 0xffff
#define ALBUM_BUDGET_US 8000000
/* Albums skipped this run, which later batches leave out. */
#define MAX_SKIPPED 256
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

/* An album: its key, its tracks as a list in the pool, what it came to, and whether it had tracks past the pool; and
 * the thumbnail of its first track that has one, NO_TRACK at thumb_p for none: in F<format>_<file>.ithmb at `at`,
 * width x height RGB565 with rows of `stride` bytes. */
struct album {
    u32 hi, lo;
    u16 first, last;
    u8 result, picture, more, thumb_file;
    u16 thumb_p, thumb_format, thumb_w, thumb_h, thumb_stride;
    u32 thumb_at;
};

static struct album albums[MAX_ALBUMS];
static u32 pool_mhit[POOL];
static u16 pool_next[POOL];
static u32 pool_used;
/* Each pooled track's album, and what links it to an ArtworkDB mhii: its database ID's low word, or with its bit in
 * pool_by_image, the image ID the mhit names at +0x160. */
static u8 pool_album[POOL];
static u32 pool_link[POOL], pool_by_image[(POOL + 31) / 32];
/* Reading ArtworkDB: its file, the next mhii and how many are left, the tries at opening it, and whether it is read. */
static int art_fd = -1;
static u32 art_at, art_left, art_tries, art_read;
static u32 skipped_hi[MAX_SKIPPED], skipped_lo[MAX_SKIPPED], nskipped_keys;
/* This batch's albums, and whether the iTunesDB has more past them; the run's totals before this batch. */
static u32 nalbums, more_left, found_before, added_before;
static int state;
static u32 task_sp;
static int db_fd = -1, song_fd = -1, scratch_fd = -1;

/* Looking: the next mhit and how many are left; the last key and its album, or -1 when covers.bin has it. */
static u32 next_track, tracks_left, last_hi, last_lo;
static int last_album, have_last;

/* Making: the album, the track being tried, as a pool index, and its picture; what the tried ones had. */
static u32 current, track_at, picture_n, saw_skip, saw_installer;
static int decoding, decoding_png, decoding_thumb, try_thumb, album_begun;
static u32 open_tries;
static const char *skip_reason;
/* What ends the run before it writes, when something does; and the tries at opening covers.bin. */
static const char *problem;
static u32 covers_tries;
static u32 added, without_art, skipped, installer_reads;
static u32 run_start, album_start, album_work, slice_mark;

static unsigned text_dirty;
/* A slice is running; Menu during one, from a wait inside Apple's file layer, asks it to stop. */
static int busy, stop_asked;
static char album_name[44];
static char line[160];

static u32 stack_here(void)
{
#ifdef __arm__
    u32 sp;
    __asm__ volatile("mov %0, sp" : "=r"(sp));
    return sp;
#else
    volatile u32 here = 0;
    return (u32)(unsigned long)&here;
#endif
}

/* Opens a file on the data volume, unless disk mode has unmounted it. */
COLD static int open_file(const char *path, int mode)
{
    return volume_gone ? -1 : apple_open(apple_current_volume(), path, mode);
}

COLD static void remember_skipped(const struct album *a)
{
    if (nskipped_keys < MAX_SKIPPED) {
        skipped_hi[nskipped_keys] = a->hi;
        skipped_lo[nskipped_keys++] = a->lo;
    }
}

COLD static int was_skipped(u32 hi, u32 lo)
{
    for (u32 i = 0; i < nskipped_keys; i++)
        if (skipped_hi[i] == hi && skipped_lo[i] == lo)
            return 1;
    return 0;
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

COLD static void format(char *out, u32 size, const char *f, ...)
{
    va_list ap;
    va_start(ap, f);
    vformat(out, size, f, ap);
    va_end(ap);
}

COLD static void say(const char *f, ...)
{
    va_list ap;
    va_start(ap, f);
    vformat(line, sizeof line, f, ap);
    va_end(ap);
    rb->log(line);
}

/* What the screen says: sentences, each starting a line, wrapped at spaces to fit LINE_PIXELS; Apple ends a line
 * that does not fit, from 7 pixels in, with an ellipsis at about 134 pixels. LINES of them fill the screen under the
 * title. */
#define LINES 6
#define LINE_PIXELS 132
#define LINE_BYTES 32
static char text[160];
static u32 text_used;
static char lines[LINES][LINE_BYTES];

/* How far a character moves the pen in Apple's bold list font, as measured on the screen, or a little more. */
static u32 char_pixels(char c)
{
    switch (c) {
    case ' ': case '.': case ',': case '\'': case '!': case ':': case ';': case 'i': case 'l': case '|':
        return 4;
    case 'm': case 'w': case 'M': case 'W':
        return 12;
    default:
        return 8;
    }
}

/* Starts what the screen says again, with one sentence. */
COLD static void status(const char *f, ...)
{
    va_list ap;
    va_start(ap, f);
    vformat(text, sizeof text, f, ap);
    va_end(ap);
    text_used = 0;
    while (text[text_used])
        text_used++;
    text_dirty = 1;
}

/* Adds a sentence to what the screen says. */
COLD static void also(const char *f, ...)
{
    va_list ap;
    if (text_used + 2 >= sizeof text)
        return;
    text[text_used++] = ' ';
    va_start(ap, f);
    vformat(text + text_used, sizeof text - text_used, f, ap);
    va_end(ap);
    while (text[text_used])
        text_used++;
    text_dirty = 1;
}

/* Lays the text out in lines: a sentence starts a line, and a word that does not fit starts the next. */
COLD static void wrap(void)
{
    u32 n = 0, len = 0, pixels = 0;
    const char *t = text;
    for (u32 i = 0; i < LINES; i++)
        lines[i][0] = 0;
    while (*t && n < LINES) {
        u32 word = 0, wide = 0;
        while (t[word] && t[word] != ' ')
            wide += char_pixels(t[word++]);
        int sentence_ends = word && t[word - 1] == '.';
        if (len && pixels + char_pixels(' ') + wide > LINE_PIXELS) {
            if (++n == LINES)
                break;
            len = pixels = 0;
        }
        if (len) {
            lines[n][len++] = ' ';
            pixels += char_pixels(' ');
        }
        for (u32 k = 0; k < word && len + 1 < LINE_BYTES; k++)
            lines[n][len++] = t[k];
        lines[n][len] = 0;
        pixels += wide;
        t += word;
        while (*t == ' ')
            t++;
        if (sentence_ends && *t) {
            n++;
            len = pixels = 0;
        }
    }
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
    /* The string's offset is checked against the file before the window reads it. */
    if (!window_fits(at, bytes))
        return -1;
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

/* The track list: the mhlt in the mhsd of type 1. Returns -2 when the file is shorter than mhbd's total length. */
COLD static int find_tracks(void)
{
    const u8 *h = window_get(0, 12);
    if (!h || le32(h) != 0x6462686d)
        return -1;
    u32 at = le32(h + 4), end = le32(h + 8);
    if (end < 12 || at < 12 || at > end)
        return -1;
    if (!window_fits(0, end)) {
        say("album-art: iTunesDB is incomplete (%u of %u bytes); restore the saved database in the installer",
            window_file_bytes(), end);
        return -2;
    }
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
    u32 head = le32(h + 4);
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
            int found = was_skipped(hi, lo) ? 1 : covers_fd < 0 ? 0 : covers_find(hi, lo, &index);
            if (found == 0) {
                /* A full batch, or a full track list, leaves the album to the next batch. */
                if (nalbums == MAX_ALBUMS || pool_used == POOL) {
                    more_left = 1;
                } else {
                    struct album *n = &albums[nalbums];
                    n->hi = hi;
                    n->lo = lo;
                    n->first = n->last = n->thumb_p = NO_TRACK;
                    n->more = 0;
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
    if (a >= 0) {
        struct album *al = &albums[a];
        if (pool_used == POOL) {
            al->more = 1;
        } else {
            u32 p = pool_used++;
            pool_mhit[p] = mhit;
            pool_next[p] = NO_TRACK;
            pool_album[p] = (u8)a;
            /* The link iOpenPod's reader follows: the image ID at +0x160 when the header has it and it is not 0,
             * else the database ID at +0x70. */
            const u8 *id = head >= 0x164 ? window_get(mhit + 0x160, 4) : 0;
            pool_by_image[p >> 5] &= ~(1u << (p & 31));
            if (id && le32(id)) {
                pool_link[p] = le32(id);
                pool_by_image[p >> 5] |= 1u << (p & 31);
            } else {
                id = head >= 0x78 ? window_get(mhit + 0x70, 4) : 0;
                pool_link[p] = id ? le32(id) : 0;
            }
            if (al->first == NO_TRACK)
                al->first = (u16)p;
            else
                pool_next[al->last] = (u16)p;
            al->last = (u16)p;
        }
    }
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

/* An APIC body's picture: the data's offset and its kind of picture; -1 when it cannot be read, or LINK for a picture
 * given as a URL, "-->". A description of any length is read past (ticket 0156). */
#define LINK 1
COLD static int picture_in_frame(u32 body, u32 size, int v22, u32 *data, u32 *kind)
{
    u32 end = body + size, i = body + 1;
    const u8 *b = window_get(body, 4);
    if (!b || size < 4)
        return -1;
    u32 encoding = b[0];
    if (b[1] == '-' && b[2] == '-' && b[3] == '>')
        return LINK;
    if (v22) {
        i += 3;
    } else {
        while (i < end && (b = window_get(i, 1)) && *b)
            i++;
        if (!b)
            return -1;
        i++;
    }
    if (i >= end || !(b = window_get(i, 1)))
        return -1;
    *kind = *b;
    i++;
    if (encoding == 1 || encoding == 2) {
        while (i + 1 < end && (b = window_get(i, 2)) && (b[0] || b[1]))
            i += 2;
        i += 2;
    } else {
        while (i < end && (b = window_get(i, 1)) && *b)
            i++;
        i++;
    }
    if (!b || i > end)
        return -1;
    *data = i;
    return 0;
}

/* Whether ID3v2.4 frames from `pos` step from one frame ID to the next, ending at padding or the tag's end, with
 * their sizes read syncsafe or plain. */
COLD static int frames_step(u32 pos, u32 tag_end, int plain)
{
    while (pos + 10 <= tag_end) {
        const u8 *f = window_get(pos, 10);
        if (!f)
            return 0;
        if (!f[0])
            return 1;
        for (u32 i = 0; i < 4; i++)
            if (!((f[i] >= 'A' && f[i] <= 'Z') || (f[i] >= '0' && f[i] <= '9')))
                return 0;
        if (!plain && (f[4] | f[5] | f[6] | f[7]) & 0x80)
            return 0;
        u32 next = pos + 10 + (plain ? be32(f + 4) : syncsafe(f + 4));
        /* A size that wraps lands back on the frame or before it. */
        if (next <= pos || next > tag_end)
            return 0;
        pos = next;
    }
    return 1;
}

/* The n-th picture in an ID3v2 tag, counting its front covers first and then the rest in the tag's order: FOUND,
 * NONE past the last, or REFUSED for one it cannot read, with skip_reason. Links are left out. */
COLD static int id3_picture(const u8 *h, u32 n, u32 *at, u32 *end)
{
    u32 major = h[3], flags = h[5], tag_end = 10 + syncsafe(h + 6), start = 10, seen = 0;
    int v22 = major == 2;
    if (major < 2 || major > 4)
        return NONE;
    if (flags & 0x80 && major < 4) {
        skip_reason = "an unsynchronised ID3 tag";
        return n ? NONE : REFUSED;
    }
    if (flags & 0x40 && major >= 3) {
        const u8 *x = window_get(start, 4);
        if (!x)
            return NONE;
        u32 skip = major == 4 ? syncsafe(x) : 4 + be32(x);
        if (skip > tag_end || skip < 4)
            return NONE;
        start += skip;
    }
    u32 head = v22 ? 6 : 10;
    /* iTunes wrote ID3v2.4 frame sizes as plain integers for years: read them so when syncsafe sizes do not step
     * from frame to frame and plain ones do, as mutagen does (ticket 0155). */
    int plain = major == 3 || (major == 4 && !frames_step(start, tag_end, 0) && frames_step(start, tag_end, 1));
    for (u32 pass = 0; pass < 2; pass++)
        for (u32 pos = start; pos + head <= tag_end;) {
            const u8 *f = window_get(pos, head);
            if (!f || !f[0])
                break;
            u32 size = v22 ? (u32)f[3] << 16 | (u32)f[4] << 8 | f[5] : plain ? be32(f + 4) : syncsafe(f + 4);
            u32 fflags = v22 ? 0 : f[9], body = pos + head;
            int is_picture = v22 ? f[0] == 'P' && f[1] == 'I' && f[2] == 'C' : le32(f) == 0x43495041;
            if (body + size > tag_end || body + size < body)
                break;
            pos = body + size;
            if (!is_picture || (major == 3 && fflags & 0xc0) || (major == 4 && fflags & 0x0c))
                continue;
            int unsynchronised = major == 4 && fflags & 0x02;
            if (major == 4 && fflags & 0x01) {
                if (size < 4)
                    continue;
                body += 4;
                size -= 4;
            }
            u32 data = 0, kind = 0;
            if (!unsynchronised && picture_in_frame(body, size, v22, &data, &kind))
                continue;
            if ((kind == 3) != (pass == 0) || seen++ != n)
                continue;
            if (unsynchronised) {
                skip_reason = "an unsynchronised picture";
                return REFUSED;
            }
            *at = data;
            *end = body + size;
            return FOUND;
        }
    return NONE;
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

/* The n-th picture in an MP4 file's covr, one in each of its data atoms. */
COLD static int mp4_picture(u32 n, u32 *at, u32 *end)
{
    int size = file_size(song_fd);
    u32 s = 0, e = size > 0 ? (u32)size : 0, b, be;
    static const u32 path[] = {0x766f6f6d, 0x61746475, 0x6174656d, 0x74736c69, 0x72766f63};
    for (u32 i = 0; i < sizeof path / sizeof path[0]; i++) {
        if (atom(s, e, path[i], &s, &e))
            return NONE;
        /* meta is a full box: a version and flags word before its children. */
        if (path[i] == 0x6174656d)
            s += 4;
    }
    for (u32 i = 0;; i++, s = be) {
        if (atom(s, e, 0x61746164, &b, &be))
            return NONE;
        /* data: a type word and a locale word, then the picture. */
        if (i == n) {
            if (be < b + 8)
                return NONE;
            *at = b + 8;
            *end = be;
            return FOUND;
        }
    }
}

/* The n-th picture of the song open in the window. */
COLD static int song_picture(u32 n, u32 *at, u32 *end)
{
    const u8 *h = window_get(0, 12);
    if (!h)
        return NONE;
    if (h[0] == 'I' && h[1] == 'D' && h[2] == '3')
        return id3_picture(h, n, at, end);
    if (le32(h + 4) == 0x70797466)
        return mp4_picture(n, at, end);
    return NONE;
}

/* ---- making the art ------------------------------------------------------------------------------------------- */

COLD static void stop_decoding(void)
{
    decoding = decoding_thumb = 0;
    png_stop();
}

COLD static void close_song(void)
{
    if (song_fd >= 0)
        apple_close(song_fd);
    song_fd = -1;
    stop_decoding();
}

/* What start_picture did. */
#define NEXT_TRACK 0
#define DECODING 1
#define TRY_AGAIN 2
#define NEXT_PICTURE 3

/* A thumbnail: the row being read, its first byte's offset and the scale's shift. */
static u32 thumb_row, thumb_base, thumb_shift;

/* Opens the album's thumbnail's .ithmb file as the song and starts reading it. DECODING, TRY_AGAIN, or NEXT_TRACK to
 * fall back on the embedded covers. */
COLD static int start_thumb(const struct album *a)
{
    char path[48];
    say("album-art: %s: a thumbnail, F%u_%u.ithmb at %u", album_name, a->thumb_format, a->thumb_file, a->thumb_at);
    format(path, sizeof path, ARTWORK_FOLDER "\\F%u_%u.ithmb", a->thumb_format, a->thumb_file);
    song_fd = open_file(path, READ);
    if (song_fd < 0) {
        if (++open_tries < OPEN_TRIES)
            return TRY_AGAIN;
        say("album-art: %s: could not open %s, error %u; trying its songs' covers", album_name, path, (u32)-song_fd);
        return NEXT_TRACK;
    }
    int size = file_size(song_fd);
    u32 need = a->thumb_at + (u32)a->thumb_stride * a->thumb_h;
    if (size < 0 || (u32)size < need || need < a->thumb_at) {
        say("album-art: %s: %s is shorter than its thumbnail; trying its songs' covers", album_name, path);
        close_song();
        return NEXT_TRACK;
    }
    window_use(song_fd);
    jpeg_width = a->thumb_w;
    jpeg_height = a->thumb_h;
    u32 side = jpeg_width < jpeg_height ? jpeg_width : jpeg_height;
    for (thumb_shift = 0; (side >> thumb_shift) > 16 * SIDE; thumb_shift++)
        ;
    if (sums_start(thumb_shift)) {
        close_song();
        return NEXT_TRACK;
    }
    thumb_row = 0;
    thumb_base = a->thumb_at;
    decoding_thumb = 1;
    return DECODING;
}

/* Rows of RGB565 little-endian pixels into the sums, as png.c adds them, until the counter passes `until`. */
COLD static int thumb_step(u32 until)
{
    const struct album *a = &albums[current];
    while (thumb_row < jpeg_height) {
        if (sums_row(thumb_row >> thumb_shift)) {
            u32 carry = 0, row = thumb_base + thumb_row * a->thumb_stride;
            for (u32 x0 = 0; x0 < jpeg_width; x0 += 128) {
                u32 n = jpeg_width - x0 < 128 ? jpeg_width - x0 : 128;
                const u8 *p = window_get(row + 2 * x0, 2 * n);
                if (!p)
                    return JPEG_BROKEN;
                for (u32 i = 0; i < n; i++) {
                    u32 v = p[2 * i] | p[2 * i + 1] << 8, r = v >> 11, g = v >> 5 & 63, b = v & 31;
                    r = r << 3 | r >> 2;
                    g = g << 2 | g >> 4;
                    b = b << 3 | b >> 2;
                    carry += (54 * r + 183 * g + 19 * b + 128) >> 8;
                    u32 add = carry >> (2 * thumb_shift);
                    carry -= add << (2 * thumb_shift);
                    sums_add((x0 + i) >> thumb_shift, add);
                }
            }
        }
        thumb_row++;
        if ((i32)(until - NOW_US()) <= 0)
            break;
    }
    return thumb_row < jpeg_height ? JPEG_MORE : JPEG_DONE;
}

/* Opens the album's track if it is not open, and starts decoding its picture picture_n. TRY_AGAIN at the next event
 * when the song would not open. */
COLD static int start_picture(void)
{
    u32 at, end;
    if (song_fd < 0) {
        u32 bytes;
        char path[128];
        window_use(db_fd);
        if (track_string(pool_mhit[track_at], MHOD_PATH, &at, &bytes))
            return NEXT_TRACK;
        /* The path's units are capped with the bytes the window reads, so a huge length cannot read past them. */
        u32 n = bytes > 2 * 126 ? 2 * 126 : bytes;
        const u8 *s = window_get(at, n);
        if (!s || n < 2)
            return NEXT_TRACK;
        /* ":iPod_Control:Music:F00:ABCD.mp3" to "iPod_Control\Music\F00\ABCD.mp3". */
        utf8(path, sizeof path, s + (s[0] == ':' && !s[1] ? 2 : 0), (n >> 1) - (s[0] == ':' && !s[1]));
        for (char *p = path; *p; p++)
            if (*p == ':')
                *p = '\\';
        song_fd = open_file(path, READ);
        if (song_fd < 0) {
            if (++open_tries < OPEN_TRIES)
                return TRY_AGAIN;
            say("album-art: could not open %s, error %u", path, (u32)-song_fd);
            skip_reason = "its song would not open";
            saw_skip = 1;
            return NEXT_TRACK;
        }
    }
    window_use(song_fd);
    int found = song_picture(picture_n, &at, &end);
    if (found == REFUSED) {
        saw_skip = 1;
        return NEXT_PICTURE;
    }
    if (found != FOUND)
        return NEXT_TRACK;
    const u8 *m = window_get(at, 8);
    decoding_png = m && m[0] == 0x89 && m[1] == 'P';
    if (!decoding_png && (!m || m[0] != 0xff || m[1] != 0xd8)) {
        skip_reason = "a picture that is neither a JPEG nor a PNG";
        saw_skip = 1;
        return NEXT_PICTURE;
    }
    int r = decoding_png ? png_start(at, end) : jpeg_start(at, end);
    if (r == JPEG_MORE)
        return DECODING;
    png_stop();
    skip_reason = r == JPEG_PROGRESSIVE ? "a progressive JPEG"
                  : r == JPEG_CMYK ? "a CMYK JPEG"
                  : r == PNG_INTERLACED ? "an interlaced PNG"
                  : r == PNG_NO_MEMORY  ? "a PNG too large for the free memory"
                  : r == PICTURE_TOO_LARGE ? "a picture of more than 16 million pixels"
                  : r == JPEG_UNSUPPORTED ? (decoding_png ? "a PNG it does not decode" : "a JPEG it does not decode")
                                          : (decoding_png ? "a broken PNG" : "a broken JPEG");
    /* What the installer on a Mac reads, which the result says. */
    saw_installer |= r == JPEG_PROGRESSIVE || r == JPEG_CMYK || r == PNG_INTERLACED || r == PNG_NO_MEMORY ||
                     r == PICTURE_TOO_LARGE;
    saw_skip = 1;
    return NEXT_PICTURE;
}

COLD static void next_song(void)
{
    close_song();
    picture_n = 0;
    track_at = pool_next[track_at];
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
            jpeg_height, decoding_thumb ? "thumbnail" : decoding_png ? "PNG" : "JPEG", jpeg_scale,
            udiv(album_work, 1000), udiv(now - album_start, 1000));
    } else if (result == NOTHING) {
        without_art++;
        say("album-art: %s: no picture", album_name);
    } else {
        skipped++;
        installer_reads += saw_installer;
        remember_skipped(a);
        say("album-art: %s: skipped, %s", album_name, skip_reason ? skip_reason : "a picture it cannot read");
    }
    close_song();
    current++;
    album_begun = 0;
}

COLD static void start_album(void)
{
    struct album *a = &albums[current];
    u32 at, bytes;
    album_name[0] = 0;
    window_use(db_fd);
    if (!track_string(pool_mhit[a->first], MHOD_ALBUM, &at, &bytes)) {
        const u8 *s = window_get(at, bytes > 80 ? 80 : bytes);
        if (s)
            utf8(album_name, sizeof album_name, s, (bytes > 80 ? 80 : bytes) >> 1);
    }
    saw_skip = saw_installer = 0;
    skip_reason = 0;
    album_begun = 1;
    track_at = a->first;
    picture_n = 0;
    /* iOpenPod's thumbnail first: it holds the person's edits, where a file's cover can be stale (ticket 0157). */
    try_thumb = a->thumb_p != NO_TRACK;
    album_start = slice_mark = NOW_US();
    album_work = 0;
    status("Album %u of %u", found_before + current + 1, found_before + nalbums);
}

static void finish(void);
static int write_covers(void);
static int batch_has_entries(void);
static void begin_batch(void);

/* Every album of the batch is done. With more albums past it, the batch is written and the run looks again, leaving
 * out the albums it skipped, so they never crowd out the rest (ticket 0156). */
COLD static void batch_done(void)
{
    if (!more_left || nskipped_keys == MAX_SKIPPED || stop_asked) {
        finish();
        return;
    }
    if (batch_has_entries() && write_covers()) {
        rb->log("album-art: could not write the batch; the run ends");
        finish();
        return;
    }
    if (scratch_fd >= 0)
        apple_close(scratch_fd);
    scratch_fd = -1;
    found_before += nalbums;
    added_before += added;
    begin_batch();
}

/* Makes art until the counter passes `until`. */
COLD static void make_some(u32 until)
{
    while ((i32)(until - NOW_US()) > 0 && !stop_asked) {
        if (decoding) {
            int r = decoding_thumb ? thumb_step(until) : decoding_png ? png_step(until) : jpeg_step(until);
            if (r == JPEG_MORE)
                return;
            int thumb = decoding_thumb;
            if (r == JPEG_DONE) {
                jpeg_picture(window);
                window_use(-1);
                /* Each picture at its place, so a short write fails its album and shifts no other (ticket 0155). */
                if (!seek_to(scratch_fd, added * PICTURE_BYTES) &&
                    apple_write(scratch_fd, window, PICTURE_BYTES) == PICTURE_BYTES) {
                    album_done(ART);
                    continue;
                }
                stop_decoding();
                skip_reason = "the picture could not be written";
                saw_skip = 1;
                if (thumb)
                    close_song();
                else
                    next_song();
                continue;
            }
            stop_decoding();
            if (thumb) {
                say("album-art: %s: its thumbnail would not read; trying its songs' covers", album_name);
                close_song();
                continue;
            }
            skip_reason = decoding_png ? "a broken PNG" : "a broken JPEG";
            saw_skip = 1;
            picture_n++;
            continue;
        }
        if (current == nalbums) {
            batch_done();
            return;
        }
        struct album *a = &albums[current];
        if (!album_begun)
            start_album();
        if (try_thumb) {
            int r = start_thumb(a);
            if (r == TRY_AGAIN)
                return;
            open_tries = 0;
            try_thumb = 0;
            if (r == DECODING)
                decoding = 1;
            continue;
        }
        if (track_at != NO_TRACK && album_work + (NOW_US() - slice_mark) < ALBUM_BUDGET_US) {
            int r = start_picture();
            if (r == TRY_AGAIN)
                return;
            open_tries = 0;
            if (r == DECODING)
                decoding = 1;
            else if (r == NEXT_PICTURE)
                picture_n++;
            else
                next_song();
            continue;
        }
        if (track_at != NO_TRACK || a->more) {
            /* Songs left untried: not "no art" for good. */
            skip_reason = track_at != NO_TRACK ? "its songs took too long to search" : "more songs than it holds";
            saw_skip = 1;
        }
        album_done(saw_skip ? SKIPPED : NOTHING);
    }
}

/* Fails the run with a sentence for the screen; nothing is written. */
COLD static void give_up(const char *sentence)
{
    problem = sentence;
    finish();
}

static int read_artwork(u32 until);

COLD static void look_some(u32 until)
{
    /* A run writes covers.bin from nothing only when there is none: with one that would not open, every album would
     * count as new and the file written would lose the installer's (ticket 0154). */
    if (covers_state == COVERS_UNREAD) {
        if (++covers_tries < OPEN_TRIES) {
            covers_open();
            return;
        }
        give_up("Could not read the art file. Try again later.");
        return;
    }
    if (covers_state == COVERS_UNKNOWN) {
        give_up("The art file is from a newer Album Art. Update RainbOS.");
        return;
    }
    if (db_fd < 0) {
        db_fd = open_file(DB_PATH, READ);
        if (db_fd < 0 && ++open_tries < OPEN_TRIES)
            return;
        window_use(db_fd);
        int r = db_fd < 0 ? -1 : find_tracks();
        if (r) {
            if (r == -2) {
                give_up("The music database is incomplete. Restore it in the installer.");
            } else {
                say("album-art: could not read the iTunesDB, error %u", db_fd < 0 ? (u32)-db_fd : 0);
                give_up("Could not read the music database.");
            }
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
    int art = read_artwork(until);
    if (art < 0) {
        give_up("Could not read the thumbnails. Try again later.");
        return;
    }
    if (!art)
        return;
    window_use(db_fd);
    if (pool_used == POOL)
        rb->log("album-art: more tracks than a batch holds; their albums try the first");
    if (!volume_gone)
        art_folder_make();
    scratch_fd = open_file(SCRATCH_PATH, WRITE);
    if (scratch_fd < 0) {
        rb->log("album-art: could not write RainbOS\\art\\update.tmp");
        give_up("Could not write the art.");
        return;
    }
    state = MAKING;
    current = 0;
    album_begun = 0;
    status("Album %u of %u", found_before + 1, found_before + nalbums);
}

/* ---- iOpenPod's thumbnails ---------------------------------------------------------------------------------- */


/* An mhni's .ithmb file name, ":F1060_1.ithmb" in UTF-16 or bytes: its format and file numbers, or -1. */
COLD static int ithmb_name(u32 mhod, u32 *format, u32 *file)
{
    const u8 *m = window_get(mhod, 0x24);
    if (!m || le32(m) != TAG('m', 'h', 'o', 'd') || le16(m + 12) != 3)
        return -1;
    u32 bytes = le32(m + 0x18), wide = m[0x1c] == 2, step = wide ? 2 : 1, n = 0, value = 0;
    u32 numbers[2];
    const u8 *t = bytes <= 64 ? window_get(mhod + 0x24, bytes) : 0;
    if (!t)
        return -1;
    /* ":F", digits, "_", digits, ".ithmb". */
    u32 i = 0;
    if (bytes < 4 * step || t[0] != ':' || t[step] != 'F')
        return -1;
    for (i = 2 * step; i < bytes && n < 2; i += step) {
        u32 c = t[i];
        if (c >= '0' && c <= '9' && value < 100000) {
            value = value * 10 + c - '0';
        } else if ((c == '_' && n == 0) || (c == '.' && n == 1)) {
            numbers[n++] = value;
            value = 0;
        } else {
            return -1;
        }
    }
    if (n != 2 || numbers[1] > 255)
        return -1;
    *format = numbers[0];
    *file = numbers[1];
    return 0;
}

/* One mhii: each pooled track it belongs to whose album has no earlier track's thumbnail takes its best picture,
 * F1060 or else the largest that is RGB565 by its size. Its length, or 0 when it is not an mhii. */
COLD static u32 read_mhii(u32 at)
{
    const u8 *m = window_get(at, 0x1c);
    if (!m || le32(m) != TAG('m', 'h', 'i', 'i') || le32(m + 8) < le32(m + 4) || le32(m + 8) < 0x1c)
        return 0;
    u32 head = le32(m + 4), total = le32(m + 8), end = at + total, image = le32(m + 0x10), dbid = le32(m + 0x14);
    u32 wanted = 0;
    for (u32 p = 0; p < pool_used; p++) {
        u32 by_image = pool_by_image[p >> 5] >> (p & 31) & 1;
        if (pool_link[p] == (by_image ? image : dbid) && pool_link[p] && p < albums[pool_album[p]].thumb_p)
            wanted = 1;
    }
    if (!wanted)
        return total;
    u32 best_format = 0, best_file = 0, best_at = 0, best_w = 0, best_h = 0, best_stride = 0;
    for (u32 c = at + head; c + 0x18 <= end;) {
        const u8 *o = window_get(c, 0x18);
        if (!o || le32(o) != TAG('m', 'h', 'o', 'd') || le32(o + 8) < 0x18 || c + le32(o + 8) > end)
            break;
        u32 next = c + le32(o + 8);
        if (le16(o + 12) == 2) {
            u32 ni = c + le32(o + 4);
            const u8 *n = window_get(ni, 0x24);
            if (n && le32(n) == TAG('m', 'h', 'n', 'i')) {
                u32 format = le32(n + 0x10), offset = le32(n + 0x14), size = le32(n + 0x18), h = le16(n + 0x20),
                    w = le16(n + 0x22), file, fmt;
                u32 stride = h ? udiv(size, h) : 0;
                int fits = w && h && w <= 2048 && h <= 2048 && stride * h == size && stride >= 2 * w &&
                           stride <= 2 * w + 64;
                if (fits && !ithmb_name(ni + le32(n + 4), &fmt, &file) && fmt == format &&
                    (best_format != 1060 && (format == 1060 || w * h > best_w * best_h))) {
                    best_format = format;
                    best_file = file;
                    best_at = offset;
                    best_w = w;
                    best_h = h;
                    best_stride = stride;
                }
            }
        }
        c = next;
    }
    if (!best_format)
        return total;
    for (u32 p = 0; p < pool_used; p++) {
        u32 by_image = pool_by_image[p >> 5] >> (p & 31) & 1;
        struct album *a = &albums[pool_album[p]];
        if (pool_link[p] == (by_image ? image : dbid) && pool_link[p] && p < a->thumb_p) {
            a->thumb_p = (u16)p;
            a->thumb_format = (u16)best_format;
            a->thumb_file = (u8)best_file;
            a->thumb_at = best_at;
            a->thumb_w = (u16)best_w;
            a->thumb_h = (u16)best_h;
            a->thumb_stride = (u16)best_stride;
        }
    }
    return total;
}

/* Reads ArtworkDB's images for the batch's tracks until the counter passes `until`: 1 when it is read, or there is
 * none, 0 for more, -1 when it is there and would not open. */
COLD static int read_artwork(u32 until)
{
    if (art_read)
        return 1;
    if (art_fd < 0) {
        art_fd = open_file(ARTWORK_DB, READ);
        if (art_fd < 0) {
            if (file_listed(ARTWORK_FOLDER, "ArtworkDB") <= 0) {
                art_read = 1;
                return 1;
            }
            return ++art_tries < OPEN_TRIES ? 0 : -1;
        }
        /* mhfd, then its mhsd sections; type 1, the images, holds an mhli whose +8 counts the mhii after it. */
        window_use(art_fd);
        const u8 *h = window_get(0, 12);
        u32 at = h && le32(h) == TAG('m', 'h', 'f', 'd') ? le32(h + 4) : 0, end = h ? le32(h + 8) : 0;
        art_left = 0;
        while (at && at + 16 <= end) {
            const u8 *d = window_get(at, 16);
            if (!d || le32(d) != TAG('m', 'h', 's', 'd') || le32(d + 8) < le32(d + 4) || le32(d + 8) < 16)
                break;
            if (le16(d + 12) == 1) {
                u32 list = at + le32(d + 4);
                const u8 *l = window_get(list, 12);
                if (l && le32(l) == TAG('m', 'h', 'l', 'i')) {
                    art_at = list + le32(l + 4);
                    art_left = le32(l + 8);
                }
                break;
            }
            at += le32(d + 8);
        }
    }
    window_use(art_fd);
    while (art_left && (i32)(until - NOW_US()) > 0 && !stop_asked) {
        u32 total = read_mhii(art_at);
        if (!total) {
            rb->log("album-art: ArtworkDB ends inside an image; read no further");
            art_left = 0;
            break;
        }
        art_at += total;
        art_left--;
    }
    if (art_left)
        return 0;
    apple_close(art_fd);
    art_fd = -1;
    window_use(db_fd);
    art_read = 1;
    return 1;
}

/* A batch's looking from the iTunesDB's first track, with covers.bin as the last batch left it. */
COLD static void begin_batch(void)
{
    nalbums = more_left = pool_used = added = current = art_read = art_tries = 0;
    have_last = album_begun = 0;
    state = LOOKING;
    window_use(db_fd);
    if (find_tracks())
        give_up("Could not read the music database.");
}

/* ---- writing covers.bin --------------------------------------------------------------------------------------- */

static u32 staged;
static int out_fd = -1, write_failed;

COLD static void out_flush(void)
{
    u8 *buf = (u8 *)jpeg_sums;
    if (staged && (out_fd < 0 || apple_write(out_fd, buf, staged) != (int)staged))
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

/* FNV-1a 64 of the old covers.bin as its bytes are copied: what covers.base keeps. */
static u32 print_hi, print_lo;

static void print(const u8 *b, u32 n)
{
    for (u32 i = 0; i < n; i++)
        fnv(&print_hi, &print_lo, b[i]);
}

/* Copies `bytes` from offset `from` of a file to the new file, through the window; the old covers.bin's go into the
 * print. */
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
        if (fd == covers_fd)
            print(p, n);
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
    /* Without covers.bin open, only a covers.bin that is not there is written from nothing. */
    if (covers_fd < 0 && covers_state != COVERS_ABSENT)
        return -1;
    /* The finished albums with an entry to add first, in key order. */
    for (u32 i = 0; i < nalbums; i++)
        if (albums[i].result == ART || albums[i].result == NOTHING)
            albums[fresh++] = albums[i];
    /* The rest are written already or never: a second write, after this one fails, must not count them again. */
    for (u32 i = fresh; i < nalbums; i++)
        albums[i].result = PENDING;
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

    out_fd = open_file(NEW_PATH, WRITE);
    if (out_fd < 0)
        return -1;
    staged = 0;
    write_failed = 0;
    print_hi = FNV_HI;
    print_lo = FNV_LO;
    out_put(h, sizeof h);
    u32 k = 0;
    if (covers_fd >= 0) {
        window_use(covers_fd);
        const u8 *old = window_get(0, HEADER_BYTES);
        if (!old)
            write_failed = 1;
        else
            print(old, HEADER_BYTES);
    }
    for (u32 i = 0; i < old_entries && !write_failed; i++) {
        const u8 *e = window_get(HEADER_BYTES + i * ENTRY_BYTES, ENTRY_BYTES);
        if (!e) {
            write_failed = 1;
            break;
        }
        u32 lo = le32(e), hi = le32(e + 4), index = le32(e + 8);
        print(e, ENTRY_BYTES);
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
        scratch_fd = open_file(SCRATCH_PATH, READ);
        if (scratch_fd < 0)
            write_failed = 1;
        else
            out_copy(scratch_fd, 0, added * PICTURE_BYTES);
    }
    out_flush();
    if (out_fd >= 0)
        apple_close(out_fd);
    out_fd = -1;
    if (!write_failed) {
        /* The print of the covers.bin it was made from, so a covers.new left whole never replaces another. */
        u8 b[8];
        int f = open_file(BASE_PATH, WRITE);
        put_le32(b, print_hi);
        put_le32(b + 4, print_lo);
        if (f < 0 || apple_write(f, b, sizeof b) != sizeof b)
            write_failed = 1;
        if (f >= 0)
            apple_close(f);
    }
    if (write_failed) {
        /* Empty covers.new, so nothing copies it. */
        int f = open_file(NEW_PATH, WRITE);
        if (f >= 0)
            apple_close(f);
        return -1;
    }
    /* covers_open finds covers.new whole and copies it over covers.bin, as at a boot after a copy cut short. */
    return covers_open();
}

/* The batch has albums finished with an entry to write. */
COLD static int batch_has_entries(void)
{
    for (u32 i = 0; i < nalbums; i++)
        if (albums[i].result == ART || albums[i].result == NOTHING)
            return 1;
    return 0;
}

/* The albums covers.bin gives a picture. */
COLD static u32 albums_with_art(void)
{
    u32 n = 0;
    if (covers_fd < 0)
        return 0;
    window_use(covers_fd);
    for (u32 i = 0; i < covers_entries; i++) {
        const u8 *e = window_get(HEADER_BYTES + i * ENTRY_BYTES, ENTRY_BYTES);
        if (!e)
            break;
        n += le32(e + 8) != NO_ART;
    }
    return n;
}

/* Ends the run: writes what it finished, at the end or when Menu stops it. */
COLD static void finish(void)
{
    u32 start = NOW_US(), found = found_before + nalbums, made = added_before + added;
    int wrote = 0, failed = 0;
    close_song();
    if (batch_has_entries()) {
        failed = write_covers() != 0;
        wrote = !failed;
    }
    if (scratch_fd >= 0)
        apple_close(scratch_fd);
    scratch_fd = -1;
    if (added) {
        /* Empty the scratch file. */
        int f = open_file(SCRATCH_PATH, WRITE);
        if (f >= 0)
            apple_close(f);
    }
    if (db_fd >= 0)
        apple_close(db_fd);
    if (art_fd >= 0)
        apple_close(art_fd);
    db_fd = art_fd = -1;
    covers_changed();
    state = DONE;
    u32 now = NOW_US();
    say("album-art: Update Album Art: %u added, %u without art, %u skipped, of %u new albums%s; %u ms%s", made,
        without_art, skipped, found, more_left ? " and more" : "", udiv(now - run_start, 1000),
        failed ? ", covers.bin NOT written" : "");
    if (wrote)
        say("album-art: covers.bin written in %u ms", udiv(now - start, 1000));
    if (volume_gone) {
        /* Disk mode stopped it inside this slice; stop_for_unmount said so. */
    } else if (problem) {
        status(problem);
    } else if (failed) {
        status("Could not write the art.");
    } else if (!found) {
        /* Every album has an entry, with art or without: counted from the entries, since albums can share a picture
         * (ticket 0156). */
        u32 art = albums_with_art(), none = covers_entries - art;
        status("Every album is already checked.");
        also(art == 1 ? "1 has art." : "%u have art.", art);
        also(none == 1 ? "1 has none." : "%u have none.", none);
    } else {
        status(found == 1 ? "1 new album." : "%u new albums.", found);
        if (made)
            also("Added art for %u.", made);
        if (without_art)
            also(without_art == 1 ? "1 has no art." : "%u have no art.", without_art);
        if (more_left)
            also("Could not read %u. Run again for more.", skipped);
        else if (skipped && installer_reads == skipped)
            also("Could not read %u, which the installer on a Mac reads.", skipped);
        else if (installer_reads)
            also("Could not read %u; the installer on a Mac reads %u.", skipped, installer_reads);
        else if (skipped)
            also("Could not read %u.", skipped);
    }
    say("album-art: the screen says: %s", text);
}

/* ---- the screen and the event loop ---------------------------------------------------------------------------- */

/* The screen is a copy of Apple's About screen, a title over a scroll view of text with no rows to choose, with text
 * of its own. Apple builds every screen at boot from the View resources under the screen container, View 0x250d,
 * and pushes one by its ID, so update_init adds four Views through the core's replace_resource:
 *
 * - SCREEN_VIEW, About's screen 0x2630 with its scroll view 0x2632 swapped for MODEL_VIEW;
 * - MODEL_VIEW, 0x2632 with its content -0xe4 swapped for CONTENT_VIEW;
 * - CONTENT_VIEW, -0xe4's first part, About's text 0x2633, alone and swapped for TEXT_VIEW, LINES lines high;
 * - TEXT_VIEW, LINES lines of text the width of the screen, each made as About's first line, the iPod's name, is
 *   made, but left-aligned as its labels are;
 *
 * and gives the container one more screen, SCREEN_VIEW, made as About's entry. Choosing the item does what About's
 * action, bytecode 0x76e, does: it sets the title and an on-enter handler, which pushes the screen, as About's
 * 0x76f does. Each line asks the browse object, commander 0x3300, for its string, a registered string ID; the browse
 * object does not know it and Apple's resource lookup answers with the line. Telling the browse object the string
 * changed, its vtable word +0x48, draws the line again. */
extern int apple_find_global(u32 scope, u32 tagged_id, u32 *slot);
extern int apple_call(u32 scope, u32 function, u32 nargs, u32 *argv, u32 *result);
extern void apple_store_ref(u32 *slot, u32 value);
extern void apple_title_save(u32 controller, u32 element);
extern void apple_title(u32 controller, u32 element, u32 string_id, u32 provider);
extern void apple_on_enter(u32 controller, u32 handler);
extern void apple_on_key(u32 controller, u32 group, u32 code, u32 handler);
extern void apple_on_return(u32 controller, u32 handler);
extern void apple_clear_key(u32 controller, u32 group, u32 code);
extern void apple_list_header(u32 list, u32 view);
extern u32 apple_resource(u32 type, int id);

#ifdef NATIVE_TEST
#define SCOPE 0u
extern void apple_list_view(u32 list, u32 view);
#else
#define apple_list_view ((void (*)(u32, u32))APPLE_LD(apple_list_view))
#define SCOPE (*(volatile u32 *)APPLE_LD(apple_script_scope))
#endif
#define NIL 0x80000001u
#define NATIVE_OBJECT 0x2c
#define FUNCTION_CODE 0x34
#define TAG_INT(n) ((((u32)(n)) << 1) | 1)
#define G_CONTROLLER 0x99d
#define G_LIST 0x99e
#define G_BROWSE 0x9ad
#define F_PUSH 0x74a
#define F_BACK 0x744
#define F_DEFAULT_KEYS 0x79e
#define TITLE_ELEMENT 0x261f
#define TITLE_PROVIDER 0x80
#define HEADER_VIEW 0x261d
#define BROWSE_ID 0x3300
#define BROWSE_CHANGED 0x48
#define TYPE_STR 0x53747220u  /* 'Str ' */
#define TYPE_VIEW 0x56696577u /* 'View' */

/* Apple's Views, and the kinds of the elements that name the parts swapped. */
#define CONTAINER 0x250d
#define ABOUT_SCREEN 0x2630
#define ABOUT_MODEL 0x2632
#define ABOUT_CONTENT (-0xe4)
#define ABOUT_TEXT 0x2633
#define KIND_REFERENCE 0x1100
#define KIND_SCROLL_HOLDER 0x1180
#define KIND_SCROLL 0x3b80
/* IDs no resource has; Long Names adds 0x6000 to 0x6006. */
#define TEXT_VIEW 0x6100
#define SCREEN_VIEW 0x6101
#define MODEL_VIEW 0x6102
#define CONTENT_VIEW 0x6103
#define LINE_HEIGHT 18

/* A View is its count of elements, then each element and a word after it. An element starts with its size in
 * bytes, its kind and a type, and the ID it names; then come its frame and the rest. */
#define EL_SIZE 0
#define EL_KIND 1
#define EL_ID 3
/* A reference's frame: its height as an anchor and a value. */
#define EL_HEIGHT 15

/* A text element, class 0x1580, as About's first line in View 0x2633: its string from a commander, its frame as
 * four constraints of an anchor and a value (the top, at the parent's or under the line above; 6 from the parent's
 * left; 18 high; 7 from its right), then a static string and the style, 0x2576 for left-aligned, as About's labels
 * have. The word after it is 4, as after About's name and labels. */
#define ELEMENT_WORDS 21
static u32 text_view[1 + LINES * (ELEMENT_WORDS + 1)];
/* Apple's container is 6,552 bytes, About's screen 184, its scroll view 88 and -0xe4 164; the copies have room for
 * more. */
static u32 container[1700], screen_view[64], model_view[32], content_view[48];
static unsigned line_ids[LINES];
static unsigned title_id, back_id, ignore_id, enter_id;

COLD static void make_text_view(void)
{
    u32 *w = text_view;
    *w++ = LINES;
    for (u32 i = 0; i < LINES; i++) {
        static const u32 element[ELEMENT_WORDS] = {
            ELEMENT_WORDS * 4, 0x1580, TYPE_STR, 0, BROWSE_ID, 0, 0x01000a00,
            0, 0, 0, 0, 0x80000002, 6, 0, 0x80000008, LINE_HEIGHT, 0, 0x80000002, (u32)-7, 0x25760000, 0};
        for (u32 k = 0; k < ELEMENT_WORDS; k++)
            w[k] = element[k];
        w[3] = line_ids[i];
        /* The first line's top is the parent's; each after it goes under the one before, as About's do. */
        w[8] = i ? 0x300 : 0x80000002;
        w += ELEMENT_WORDS;
        *w++ = 4;
    }
}

/* A View's size in words, or 0 when it does not fit in `most`. */
COLD static u32 view_words(const u32 *v, u32 most)
{
    u32 at = 1;
    for (u32 n = v[0]; n && at < most; n--)
        at += (v[at] >> 2) + 1;
    return at <= most ? at : 0;
}

/* The word index of the element of a kind that names an ID, or 0. */
COLD static u32 find(const u32 *v, u32 words, u32 kind, int id)
{
    for (u32 n = v[0], at = 1; n && at < words; n--, at += (v[at] >> 2) + 1)
        if (v[at + EL_KIND] == kind && (i16)v[at + EL_ID] == id)
            return at;
    return 0;
}

/* Copies Apple's View `id` into `out` and makes the element of `kind` that names `old` name `new`. Returns its
 * index, or 0 when the View is not as stock. */
COLD static u32 copy_view(u32 *out, u32 most, int id, u32 kind, int old, u32 new)
{
    const u32 *v = (const u32 *)apple_resource(TYPE_VIEW, id);
    u32 words = v ? view_words(v, most) : 0, at;
    if (!words || !(at = find(v, words, kind, old)))
        return 0;
    for (u32 k = 0; k < words; k++)
        out[k] = v[k];
    out[at + EL_ID] = new;
    return at;
}

/* Makes the Views; 0, or -1 when Apple's are not as stock. */
COLD static int make_views(const struct rainbos_api *api)
{
    const u32 *stock = (const u32 *)apple_resource(TYPE_VIEW, CONTAINER);
    u32 words, at, size;
    make_text_view();
    if (!copy_view(screen_view, sizeof screen_view / 4, ABOUT_SCREEN, KIND_SCROLL_HOLDER, ABOUT_MODEL, MODEL_VIEW)
        || !copy_view(model_view, sizeof model_view / 4, ABOUT_MODEL, KIND_SCROLL, ABOUT_CONTENT, CONTENT_VIEW)
        || !(at = copy_view(content_view, sizeof content_view / 4, ABOUT_CONTENT, KIND_REFERENCE, ABOUT_TEXT,
                            TEXT_VIEW)))
        return -1;
    /* -0xe4 holds About's text and a second part under it; the copy keeps the first, as high as the lines. */
    size = content_view[at + EL_SIZE] >> 2;
    if (at != 1 || size + 2 > sizeof content_view / 4)
        return -1;
    content_view[0] = 1;
    content_view[at + EL_HEIGHT] = LINES * LINE_HEIGHT;
    content_view[at + size] = 0;
    /* The container with one more screen, an entry as About's. */
    if (!stock || !(words = view_words(stock, sizeof container / 4))
        || !(at = find(stock, words, KIND_REFERENCE, ABOUT_SCREEN)))
        return -1;
    size = (stock[at] >> 2) + 1;
    if (words + size > sizeof container / 4)
        return -1;
    for (u32 k = 0; k < words; k++)
        container[k] = stock[k];
    for (u32 k = 0; k < size; k++)
        container[words + k] = stock[at + k];
    container[0]++;
    container[words + EL_ID] = SCREEN_VIEW;
    return api->replace_resource(TYPE_VIEW, TEXT_VIEW, 0, text_view)
        || api->replace_resource(TYPE_VIEW, CONTENT_VIEW, 0, content_view)
        || api->replace_resource(TYPE_VIEW, MODEL_VIEW, 0, model_view)
        || api->replace_resource(TYPE_VIEW, SCREEN_VIEW, 0, screen_view)
        || api->replace_resource(TYPE_VIEW, CONTAINER, stock, container) ? -1 : 0;
}

static u32 word(u32 address) { return *(volatile u32 *)address; }

static u32 global(u32 id)
{
    u32 slot = NIL;
    apple_find_global(SCOPE, RAINBOS_TAG_ID(id), &slot);
    return slot;
}

/* The C object of a native global; the global keeps it, so the lookup's reference is released. */
static u32 native(u32 id)
{
    u32 slot = global(id), object;
    if (slot == NIL)
        return 0;
    object = word(slot + NATIVE_OBJECT) & ~1u;
    apple_store_ref(&slot, NIL);
    return object;
}

static void call(u32 id, u32 nargs, u32 *argv)
{
    u32 slot = global(id), result = NIL;
    if (slot == NIL)
        return;
    apple_call(SCOPE, word(slot + FUNCTION_CODE), nargs, argv, &result);
    apple_store_ref(&result, NIL);
    apple_store_ref(&slot, NIL);
}

/* Lays the text out again and tells each line its string changed, so the screen draws it. */
COLD static void redraw(void)
{
    u32 browse = native(G_BROWSE);
    wrap();
    text_dirty = 0;
    if (!browse)
        return;
    u32 vtable = word(browse);
    for (u32 i = 0; i < LINES; i++)
        ((void (*)(u32, u32, u32))(vtable + word(vtable + BROWSE_CHANGED)))(browse, TYPE_STR, line_ids[i]);
}

/* Menu, or any other way out: stop and keep what is finished. */
static void closed(void)
{
    if (busy)
        stop_asked = 1;
    else if (state == LOOKING || state == MAKING)
        finish();
    text_dirty = 0;
}

/* The screen's on-enter handler, as About's 0x76f, once the action has returned: push it and show the text. */
static int enter(u32 receiver, u32 nargs, u32 *argv, u32 *result)
{
    u32 controller = native(G_CONTROLLER), list = native(G_LIST), screen = TAG_INT(SCREEN_VIEW);
    (void)receiver, (void)nargs, (void)argv, (void)result;
    if (!controller || !list)
        return 1;
    wrap();
    apple_list_header(list, HEADER_VIEW);
    call(F_PUSH, 1, &screen);
    apple_list_view(list, TEXT_VIEW);
    apple_on_key(controller, RAINBOS_KEY_UP, RAINBOS_KEY_MENU, RAINBOS_TAG_ID(back_id));
    /* Nothing on the screen is chosen; Select is bound so that Settings' handler does not run under it. */
    apple_on_key(controller, RAINBOS_KEY_UP, RAINBOS_KEY_SELECT, RAINBOS_TAG_ID(ignore_id));
    return 1;
}

static int back(u32 receiver, u32 nargs, u32 *argv, u32 *result)
{
    (void)receiver, (void)result;
    closed();
    call(F_BACK, nargs, argv);
    return 1;
}

static int ignore(u32 receiver, u32 nargs, u32 *argv, u32 *result)
{
    (void)receiver, (void)nargs, (void)argv, (void)result;
    return 1;
}

/* A run from the start. */
COLD static void begin(void)
{
    covers_reopen();
    if (covers_fd < 0)
        covers_open();
    covers_tries = 1;
    problem = 0;
    found_before = added_before = nskipped_keys = installer_reads = pool_used = current = art_read = art_tries = 0;
    nalbums = more_left = added = without_art = skipped = 0;
    have_last = 0;
    decoding = 0;
    stop_asked = 0;
    run_start = NOW_US();
    status("Looking for albums");
    state = LOOKING;
    open_tries = 0;
}

COLD static int start(u32 receiver, u32 nargs, u32 *argv, u32 *result)
{
    (void)receiver, (void)nargs, (void)argv, (void)result;
    u32 controller = native(G_CONTROLLER);
    if (!controller)
        return 1;
    /* Chosen again while a run goes on, after leaving its screen another way than Menu: the screen shows it. */
    if (state == LOOKING || state == MAKING) {
        rb->log("album-art: Update Album Art chosen while it runs; its screen shows the run");
        text_dirty = 1;
    } else {
        begin();
    }
    apple_title_save(controller, TITLE_ELEMENT);
    apple_title(controller, TITLE_ELEMENT, title_id, TITLE_PROVIDER);
    /* Saved on Settings, as the core's lists save them: Menu back to it binds them as they were. */
    apple_clear_key(controller, RAINBOS_KEY_UP, RAINBOS_KEY_PLAY);
    apple_clear_key(controller, RAINBOS_KEY_UP, RAINBOS_KEY_MENU);
    apple_clear_key(controller, RAINBOS_KEY_UP, RAINBOS_KEY_SELECT);
    apple_on_enter(controller, RAINBOS_TAG_ID(enter_id));
    apple_on_return(controller, RAINBOS_TAG_ID(F_DEFAULT_KEYS));
    return 1;
}

/* Every event the interface task receives, several times a second: a slice of the work, then the text if it changed. */
void on_event(u32 *r)
{
    (void)r;
    cache_share_return();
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
    if (text_dirty)
        redraw();
    busy = 0;
}

/* The core calls this just before disk mode unmounts the data volume for a computer on USB (on_unmount, ticket
 * 0126), in the interface task, which waits there while any file on the volume is open. A run stops where it is and
 * keeps nothing, so covers.bin stays as it was: writing the finished albums would hold the computer for as long as
 * a whole covers.bin takes, and the next run makes them again. The scratch file is emptied. A write of covers.new
 * cut short leaves it whole, and the next open of covers.bin finishes the copy, or not whole, and nothing copies
 * it. Should the unmount come inside a slice, from a wait in Apple's file layer, every file is closed all the same,
 * and the slice, finding them closed, ends the run when it returns. */
static void stop_for_unmount(void)
{
    if (state != LOOKING && state != MAKING)
        return;
    int making = state == MAKING;
    close_song();
    window_use(-1);
    if (out_fd >= 0)
        apple_close(out_fd);
    if (scratch_fd >= 0)
        apple_close(scratch_fd);
    if (db_fd >= 0)
        apple_close(db_fd);
    if (art_fd >= 0)
        apple_close(art_fd);
    out_fd = scratch_fd = db_fd = art_fd = -1;
    if (making) {
        /* The last file it touches before the unmount, which volume_gone would refuse. */
        int f = apple_open(apple_current_volume(), SCRATCH_PATH, WRITE);
        if (f >= 0)
            apple_close(f);
    }
    stop_asked = 1;
    state = DONE;
    say("album-art: Update Album Art stopped for a USB connection while %s; kept none of its %u albums",
        making ? "making art" : "looking", nalbums);
    status("Stopped for a USB connection.");
}

static unsigned no_value(void)
{
    return 0;
}

void update_init(const struct rainbos_api *api)
{
    task_sp = stack_here();
    api->on_unmount(stop_for_unmount);
    unsigned id = api->register_function(start), label = api->register_string(LABEL);
    unsigned value = api->register_value(no_value);
    int lines_ok = 1;
    title_id = api->register_string(TITLE);
    back_id = api->register_function(back);
    ignore_id = api->register_function(ignore);
    enter_id = api->register_function(enter);
    /* The lines' text changes as the run goes; the lookup reads it each time a line draws. */
    for (u32 i = 0; i < LINES; i++)
        lines_ok &= (line_ids[i] = api->register_string(lines[i])) != 0;
    if (!id || !label || !title_id || !value || !back_id || !ignore_id || !enter_id || !lines_ok)
        api->log("album-art: no Update Album Art in Settings; the core's tables are full");
    else if (make_views(api))
        api->log("album-art: no Update Album Art in Settings; Apple's About screen is not as stock");
    else if (api->add_setting(RAINBOS_SETTING_CONTRAST, RAINBOS_TAG_ID(id), label, value))
        api->log("album-art: no Update Album Art in Settings; the core's tables are full");
    else
        api->log("album-art: Update Album Art after Contrast in Settings");
}
