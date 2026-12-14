/* Chapters on the iPod Video's RetailOS 1.3 (ticket 0260): chapters.c's design on 1.3's library, player and Now
 * Playing code, which are 3.1.1's with the fields moved; chapters.c builds for every other model and this file for the
 * Video. The addresses are in rainbos-video's sdk/apple.ld.
 *
 * Holding Select on an episode, a book or a song with chapters opens Options with a Chapters row, which lists the
 * chapters by start time and name; choosing one plays from its start. Two kinds of chapters: a database list (kind
 * 17), which 1.3 keeps as an object in the track's extension and whose count, starts and names Apple's own calls give;
 * and an AAC file's chapter track, a QuickTime text track, which this reads from the file: the samples' times and
 * where each sample, a title, lies, and then each title as its row draws.
 *
 * While an item with chapters plays, Now Playing's counter reads the chapter, "Ch 3 of 12", instead of the item's
 * place in its queue. Apple's calls give the playing chapter of a database list. 1.3's player reads no chapter track,
 * so for one this finds the chapter from the playing position in the table it read, while the playing track is the
 * one it last listed. At each elapsed-time lookup, several a second, this tells Now Playing the counter changed when
 * the chapter has, and Apple asks for it again. */

#if defined(RAINBOS_MODEL_IPOD_VIDEO_5G) || defined(RAINBOS_MODEL_IPOD_VIDEO_5_5G)

#include "rainbos.h"

typedef rainbos_u32 u32;
typedef unsigned short u16;
typedef unsigned char u8;
typedef unsigned long long u64;

extern int apple_read(int file, void *buf, u32 len);
extern long long apple_seek(int file, u32 zero, u64 offset, int whence);
extern void apple_close(int file);
extern u32 apple_browse_list(u32 browser);
extern u32 apple_browse_main(u32 browser);
extern u32 apple_play_order(u32 browser);
extern int apple_browse_keep(u32 browser, u32 entry, u32 zero);
extern u32 apple_browse_nth(u32 list, u32 order, u32 filter, u32 i);
extern void apple_hold_pools(u32 db);
extern void apple_release_pools(u32 db);
extern u32 apple_chapter_count(u32 object);
extern u32 apple_chapter_start(u32 object, u32 n);
extern int apple_chapter_name(u32 object, u32 ms, u32 tag, u32 zero, u32 bytes, u16 *buf);
extern int apple_play_row(u32 browser, int row, u32 zero);
extern int apple_play_seek(u32 audio, u32 ms);
extern int apple_audio_ready(u32 audio);
extern u32 apple_player_entry(u32 player, u32 position);
extern int apple_find_global(u32 scope, u32 tagged_id, u32 *slot);
extern void apple_store_ref(u32 *slot, u32 value);
extern int apple_call(u32 scope, u32 function, u32 nargs, u32 *argv, u32 *result);
extern int apple_audio_chapters(u32 audio, u32 *count);
extern int apple_audio_chapter(u32 audio, u32 *index, u32 *start);

#define NIL 0x80000001u
#define SCOPE (*(volatile u32 *)APPLE_LD(apple_script_scope))
#define FUNCTION_CODE 0x34
#define F_NOW_PLAYING APPLE_LD(apple_function_now_playing)

/* The browse object answers Now Playing's strings: the counter, which it formats into its + 0x40, and the elapsed
 * time. Its vtable + 0x54 tells the screens showing a string that it changed. */
#define BROWSE_BROWSER 0x1c
#define BROWSE_COUNTER 0x40
#define COUNTER_BYTES 64
#define BROWSE_CHANGED 0x54
#define TYPE_STR 0x53747220u /* 'Str ' */
#define STR_COUNTER 0x63c3

/* The main browser's preferences, whose + 4 is the audio object; the audio object's fields. */
#define MAIN_PREFS 0xca0
#define MAIN_DB 0xcf8
#define PREFS_AUDIO 4
#define AUDIO_PLAYING 0x2a4
#define AUDIO_ITEM_FLAGS 0x2a8
#define AUDIO_DATABASE_CHAPTERS 0x20000000u
#define AUDIO_POSITION 0x2778
#define NONE (~0u)

#define PLAYER (*(volatile u32 *)APPLE_LD(apple_player))
#define PLAYER_POSITION 0x14
#define BROWSER_FILTER 0xc38
#define LIST_ROOT 0x28
#define ROOT_TRACKS 0x32
#define ENTRY_TRACK 0x20
#define TRACK_EXTENSION 0x10
#define EXTENSION_CHAPTERS 0x14
#define TRACK_PATH 0xb8
#define PATH_CHARS 35
#define TAG_NAME 0x6e616d65u
#define READ 1
#define FROM_START (-1)
#define FROM_END 1

/* More than the core's audiobook tables hold, 1024, would not tick on Now Playing anyway. */
#define MAX_CHAPTERS 1024
#define NAME_UNITS 128
#define NAME_BYTES 255
#define TEXT_BYTES (3 * NAME_UNITS + 16)

static const struct rainbos_api *rb;

/* The held row, its track and its chapters: the database object, or the file's table. */
static u32 held_browser;
static int held_row;
static u32 track;
static u32 object;
static u32 count;
static u32 *starts, *offsets, *sizes;
static char path[sizeof "iPod_Control\\Music\\" + PATH_CHARS];
static char text[TEXT_BYTES];
/* A database chapter's name as 0x90968 gives it: the length, then the units. It byte-swaps as many units as the name
 * holds, up to 255, whatever the buffer, so the buffer is the 0x200 bytes Apple's own caller 0xac32c passes. */
static u16 name_units[0x100];
static u32 failed = ~0u;
/* A chosen chapter's start, for the item that started for it: 1.3 loads an item after it starts, and a seek before
 * then is lost, so the seek waits for the load. */
static u32 pending, pending_ms;

static u32 word(u32 address) { return *(volatile u32 *)address; }

static void call(u32 id)
{
    u32 slot = NIL, result = NIL;
    apple_find_global(SCOPE, RAINBOS_TAG_ID(id), &slot);
    if (slot == NIL)
        return;
    apple_call(SCOPE, word(slot + FUNCTION_CODE), 0, 0, &result);
    apple_store_ref(&result, NIL);
    apple_store_ref(&slot, NIL);
}

static u32 udiv(u32 a, u32 b)
{
    u32 q = 0, r = 0;
    for (int i = 31; i >= 0; i--) {
        r = r << 1 | ((a >> i) & 1);
        if (r >= b) {
            r -= b;
            q |= 1u << i;
        }
    }
    return q;
}

/* a / b for a below 2^63, by long division. */
static u32 udiv64(u64 a, u32 b)
{
    u64 q = 0, r = 0;
    for (int i = 63; i >= 0; i--) {
        r = r << 1 | ((a >> i) & 1);
        if (r >= b) {
            r -= b;
            q |= (u64)1 << i;
        }
    }
    return (u32)q;
}

static u32 audio_of(u32 browser)
{
    u32 main = browser ? apple_browse_main(browser) : 0, prefs = main ? word(main + MAIN_PREFS) : 0;
    return prefs ? word(prefs + PREFS_AUDIO) : 0;
}

/* The track the player is on, or 0. */
static u32 playing_track(void)
{
    u32 player = PLAYER, entry = player ? apple_player_entry(player, word(player + PLAYER_POSITION)) : 0;
    return entry ? word(entry + ENTRY_TRACK) : 0;
}

/* The track of a row of the browse list: the row-th entry it keeps, walked as Apple's add of a row, 0x92bbc, walks
 * it. */
static u32 row_track(u32 browser, int row)
{
    u32 list = apple_browse_list(browser), main = apple_browse_main(browser), db, found = 0, n, order, filter, node;
    if (row < 0 || !list || !word(list + LIST_ROOT) || !main || !(db = word(main + MAIN_DB)))
        return 0;
    n = *(volatile u16 *)(word(list + LIST_ROOT) + ROOT_TRACKS);
    order = apple_play_order(browser);
    filter = *(volatile u8 *)(browser + BROWSER_FILTER);
    apple_hold_pools(db);
    for (u32 i = 0; i < n; i++) {
        if (!(node = apple_browse_nth(list, order, filter, i)))
            break;
        if (apple_browse_keep(browser, node, 0) && !row--) {
            found = word(node + ENTRY_TRACK);
            break;
        }
    }
    apple_release_pools(db);
    return found;
}

/* Reading the file, through a small window. */
static int fd = -1;
static u32 window_at = ~0u, window_len;
static u8 window[512];

static int seek(u32 at, int whence)
{
    long long r = apple_seek(fd, 0, at, whence);
    return r < 0 || r > 0x7fffffff ? -1 : (int)r;
}

static int fill(u32 at)
{
    int got;
    at &= ~(u32)(sizeof window - 1);
    if (at == window_at)
        return 0;
    window_at = ~0u;
    if (seek(at, FROM_START) < 0 || (got = apple_read(fd, window, sizeof window)) <= 0)
        return -1;
    window_at = at;
    window_len = (u32)got;
    return 0;
}

static int byte_at(u32 at, u32 *v)
{
    if (fill(at) || (at & (sizeof window - 1)) >= window_len)
        return -1;
    *v = window[at & (sizeof window - 1)];
    return 0;
}

/* The big-endian word at a file offset. */
static int be32(u32 at, u32 *v)
{
    u32 b, r = 0;
    for (u32 i = 0; i < 4; i++) {
        if (byte_at(at + i, &b))
            return -1;
        r = r << 8 | b;
    }
    *v = r;
    return 0;
}

/* The first box of a kind in [*at, end): its body and end. *at moves past it, so a loop finds the next. */
static int find_box(u32 *at, u32 end, u32 kind, u32 *body, u32 *body_end)
{
    u32 size, k, hl, high;
    while (*at + 8 <= end) {
        if (be32(*at, &size) || be32(*at + 4, &k))
            return -1;
        hl = 8;
        if (size == 1) {
            if (be32(*at + 8, &high) || high || be32(*at + 12, &size))
                return -1;
            hl = 16;
        } else if (!size) {
            size = end - *at;
        }
        if (size < hl || size > end - *at)
            return -1;
        *at += size;
        if (k == kind) {
            *body = *at - size + hl;
            *body_end = *at;
            return 0;
        }
    }
    return -1;
}

static int find_path(u32 at, u32 end, const u32 *kinds, u32 n, u32 *body, u32 *body_end)
{
    for (u32 i = 0; i < n; i++) {
        if (find_box(&at, end, kinds[i], body, body_end))
            return -1;
        at = *body;
        end = *body_end;
    }
    return 0;
}

#define BOX(a, b, c, d) ((u32)(a) << 24 | (u32)(b) << 16 | (u32)(c) << 8 | (u32)(d))

static u32 track_id(u32 trak, u32 trak_end)
{
    static const u32 tkhd[] = {BOX('t', 'k', 'h', 'd')};
    u32 b, e, version, id;
    if (find_path(trak, trak_end, tkhd, 1, &b, &e) || be32(b, &version))
        return 0;
    return be32(b + (version >> 24 ? 20 : 12), &id) ? 0 : id;
}

static void forget_table(void)
{
    rb->free(starts);
    rb->free(offsets);
    rb->free(sizes);
    starts = offsets = sizes = 0;
}

/* Reads the chapter track's table: each sample's start in ms, offset and size. Returns how many, or 0. */
static u32 read_table(u32 moov, u32 moov_end)
{
    static const u32 chap[] = {BOX('t', 'r', 'e', 'f'), BOX('c', 'h', 'a', 'p')};
    static const u32 mdhd[] = {BOX('m', 'd', 'i', 'a'), BOX('m', 'd', 'h', 'd')};
    static const u32 stbl[] = {BOX('m', 'd', 'i', 'a'), BOX('m', 'i', 'n', 'f'), BOX('s', 't', 'b', 'l')};
    u32 at = moov, trak, trak_end, b, e, chapter_id = 0, version, scale, n = 0;
    u32 stts, stts_end, stsc, stsc_end, stsz, stsz_end, stco, stco_end, entries, uniform;
    u64 units = 0;
    while (!chapter_id && !find_box(&at, moov_end, BOX('t', 'r', 'a', 'k'), &trak, &trak_end))
        if (!find_path(trak, trak_end, chap, 2, &b, &e) && e - b >= 4 && be32(b, &chapter_id))
            chapter_id = 0;
    if (!chapter_id)
        return 0;
    at = moov;
    do
        if (find_box(&at, moov_end, BOX('t', 'r', 'a', 'k'), &trak, &trak_end))
            return 0;
    while (track_id(trak, trak_end) != chapter_id);
    if (find_path(trak, trak_end, mdhd, 2, &b, &e) || be32(b, &version)
        || be32(b + (version >> 24 ? 20 : 12), &scale) || !scale || find_path(trak, trak_end, stbl, 3, &b, &e))
        return 0;
    at = b;
    if (find_box(&at, e, BOX('s', 't', 't', 's'), &stts, &stts_end))
        return 0;
    at = b;
    if (find_box(&at, e, BOX('s', 't', 's', 'c'), &stsc, &stsc_end))
        return 0;
    at = b;
    if (find_box(&at, e, BOX('s', 't', 's', 'z'), &stsz, &stsz_end))
        return 0;
    at = b;
    if (find_box(&at, e, BOX('s', 't', 'c', 'o'), &stco, &stco_end))
        return 0;

    /* The starts, from the durations. */
    if (be32(stts + 4, &entries))
        return 0;
    for (u32 i = 0; i < entries && n < MAX_CHAPTERS; i++) {
        u32 samples, delta;
        if (be32(stts + 8 + 8 * i, &samples) || be32(stts + 12 + 8 * i, &delta))
            return 0;
        n += samples < MAX_CHAPTERS - n ? samples : MAX_CHAPTERS - n;
    }
    if (!n || !(starts = rb->alloc(4 * n)) || !(offsets = rb->alloc(4 * n)) || !(sizes = rb->alloc(4 * n)))
        return 0;
    for (u32 i = 0, k = 0; i < entries && k < n; i++) {
        u32 samples, delta;
        be32(stts + 8 + 8 * i, &samples);
        be32(stts + 12 + 8 * i, &delta);
        for (; samples && k < n; samples--, k++) {
            starts[k] = udiv64(units * 1000, scale);
            units += delta;
        }
    }

    /* The sizes, then the offsets, chunk by chunk. */
    if (be32(stsz + 4, &uniform))
        return 0;
    for (u32 k = 0; k < n; k++)
        if (uniform)
            sizes[k] = uniform;
        else if (be32(stsz + 12 + 4 * k, &sizes[k]))
            return 0;
    {
        u32 runs, chunks, run = 0, first, per = 0, next_first, k = 0;
        if (be32(stsc + 4, &runs) || be32(stco + 4, &chunks) || !runs)
            return 0;
        if (be32(stsc + 8, &first) || be32(stsc + 12, &per))
            return 0;
        for (u32 c = 1; c <= chunks && k < n; c++) {
            u32 offset;
            while (run + 1 < runs && !be32(stsc + 8 + 12 * (run + 1), &next_first) && next_first <= c) {
                run++;
                if (be32(stsc + 12 + 12 * run, &per))
                    return 0;
            }
            if (be32(stco + 8 + 4 * (c - 1), &offset))
                return 0;
            for (u32 s = 0; s < per && k < n; s++, k++) {
                offsets[k] = offset;
                offset += sizes[k];
            }
        }
        if (k < n)
            return 0;
    }
    return n;
}

static int open_track_file(void)
{
    char *q = path;
    const char *prefix = "iPod_Control\\Music\\";
    while (*prefix)
        *q++ = *prefix++;
    for (u32 i = 0; i < PATH_CHARS; i++)
        if (!(*q++ = *(volatile char *)(track + TRACK_PATH + i)))
            break;
    *q = 0;
    window_at = ~0u;
    fd = apple_open(apple_current_volume(), path, READ);
    return fd;
}

static void close_track_file(void)
{
    if (fd >= 0)
        apple_close(fd);
    fd = -1;
}

/* Whether the path names an MP4 file, by its extension. */
static int mp4_path(void)
{
    u32 n = 0;
    char e[4];
    while (n < PATH_CHARS && *(volatile char *)(track + TRACK_PATH + n))
        n++;
    if (n < 4 || *(volatile char *)(track + TRACK_PATH + n - 4) != '.')
        return 0;
    for (u32 i = 0; i < 3; i++)
        e[i] = (char)(*(volatile char *)(track + TRACK_PATH + n - 3 + i) | 0x20);
    return e[0] == 'm' && (e[1] == '4' || e[1] == 'p') && (e[2] == 'a' || e[2] == 'b' || e[2] == '4' || e[2] == 'p');
}

static u32 chapter_object(u32 t)
{
    u32 extension = word(t + TRACK_EXTENSION);
    return extension ? word(extension + EXTENSION_CHAPTERS) : 0;
}

/* The chapters of the held row's track, read again when the track changes. */
static void load(u32 browser, int row)
{
    u32 t = row_track(browser, row), at = 0, moov, moov_end;
    int size;
    if (t == track && t)
        return;
    track = t;
    object = 0;
    count = 0;
    forget_table();
    if (!t)
        return;
    if ((object = chapter_object(t))) {
        count = apple_chapter_count(object);
        if (count > MAX_CHAPTERS * 64)
            count = 0;
        return;
    }
    if (!mp4_path() || open_track_file() < 0)
        return;
    size = seek(0, FROM_END);
    if (size > 0 && !find_box(&at, (u32)size, BOX('m', 'o', 'o', 'v'), &moov, &moov_end))
        count = read_table(moov, moov_end);
    if (!count)
        forget_table();
    close_track_file();
}

static u32 chapter_start(u32 row)
{
    return object ? apple_chapter_start(object, row) : starts[row];
}

static char *put_number(char *q, u32 v, u32 width)
{
    char digits[10];
    u32 n = 0;
    do {
        u32 d = udiv(v, 10);
        digits[n++] = (char)('0' + v - 10 * d);
        v = d;
    } while (v);
    while (n < width)
        digits[n++] = '0';
    while (n)
        *q++ = digits[--n];
    return q;
}

static char *put_unit(char *q, char *end, u32 c)
{
    if (c >= 0xd800 && c < 0xe000)
        c = '?';
    if (c < 0x80 && q + 1 <= end) {
        *q++ = (char)c;
    } else if (c < 0x800 && q + 2 <= end) {
        *q++ = (char)(0xc0 | c >> 6);
        *q++ = (char)(0x80 | (c & 0x3f));
    } else if (q + 3 <= end) {
        *q++ = (char)(0xe0 | c >> 12);
        *q++ = (char)(0x80 | (c >> 6 & 0x3f));
        *q++ = (char)(0x80 | (c & 0x3f));
    }
    return q;
}

/* An AAC chapter's title, a QuickTime text sample: a 16-bit length and the text, UTF-16BE after a byte order mark
 * and UTF-8 otherwise. */
static char *put_sample(char *q, char *end, u32 row)
{
    u32 at = offsets[row], len, hi, lo, b;
    if (sizes[row] < 2 || byte_at(at, &hi) || byte_at(at + 1, &lo))
        return q;
    len = hi << 8 | lo;
    if (len > sizes[row] - 2)
        len = sizes[row] - 2;
    if (len > NAME_BYTES)
        len = NAME_BYTES;
    at += 2;
    if (len >= 2 && !byte_at(at, &hi) && !byte_at(at + 1, &lo) && hi == 0xfe && lo == 0xff) {
        for (u32 i = 2; i + 1 < len; i += 2)
            if (!byte_at(at + i, &hi) && !byte_at(at + i + 1, &lo))
                q = put_unit(q, end, hi << 8 | lo);
        return q;
    }
    for (u32 i = 0; i < len && q < end; i++)
        if (!byte_at(at + i, &b))
            *q++ = b < 0x20 ? ' ' : (char)b;
    return q;
}

/* "12:30 Name", or "1:02:30 Name" from an hour on. */
static const char *chapter_text(unsigned row)
{
    u32 s = udiv(chapter_start(row), 1000), h = udiv(s, 3600), m = udiv(s - 3600 * h, 60);
    char *q = text, *end = text + sizeof text - 1;
    if (row == failed)
        return "Unavailable";
    if (h) {
        q = put_number(q, h, 1);
        *q++ = ':';
    }
    q = put_number(q, m, h ? 2 : 1);
    *q++ = ':';
    q = put_number(q, s - 3600 * h - 60 * m, 2);
    *q++ = ' ';
    if (object) {
        name_units[0] = 0;
        if (!apple_chapter_name(object, chapter_start(row), TAG_NAME, 0, sizeof name_units, name_units))
            for (u32 i = 1; i <= name_units[0] && i <= NAME_UNITS; i++)
                q = put_unit(q, end, name_units[i]);
    } else if (open_track_file() >= 0) {
        q = put_sample(q, end, row);
        close_track_file();
    }
    *q = 0;
    return text;
}

/* Plays the held track from the chapter's start: from where it is if it plays, else started as Select starts it,
 * and then from the chapter's start once it has loaded. */
static void choose_chapter(unsigned row)
{
    u32 audio = audio_of(held_browser), ms = chapter_start(row);
    if (!audio)
        goto fail;
    pending = 0;
    if (playing_track() == track && apple_audio_ready(audio)) {
        apple_play_seek(audio, ms);
    } else {
        if (playing_track() != track) {
            apple_play_row(held_browser, held_row, 0);
            if (playing_track() != track)
                goto fail;
        }
        pending = 1;
        pending_ms = ms;
    }
    rb->close_list();
    rb->close_list();
    call(F_NOW_PLAYING);
    return;
fail:
    failed = row;
    rb->redraw_row(row);
}

/* The seek a choice left waiting, once its item has loaded; dropped if another item plays by then. */
static void seek_pending(u32 browse)
{
    u32 audio = audio_of(word(browse + BROWSE_BROWSER));
    if (!pending || !audio || !apple_audio_ready(audio))
        return;
    pending = 0;
    if (playing_track() == track)
        apple_play_seek(audio, pending_ms);
}

static struct rainbos_list chapters = {0, 0, chapter_text, choose_chapter, 0};

static const char *option_text(u32 browser, int row)
{
    load(browser, row);
    return count ? "Chapters" : 0;
}

static int option_choose(u32 browser, int row)
{
    load(browser, row);
    if (!count)
        return -1;
    held_browser = browser;
    held_row = row;
    failed = ~0u;
    chapters.rows = count;
    return rb->open_list(&chapters);
}

static const struct rainbos_option option = {option_text, option_choose};

/* The chapter the counter shows, or NONE. */
static u32 counter_chapter = NONE;

/* The playing chapter, from 0, and the count, when what plays has chapters: a database list's from Apple's calls, or
 * a chapter track's from the table this read, while its track plays. */
static int playing_chapter(u32 browse, u32 *index, u32 *n)
{
    u32 audio = audio_of(word(browse + BROWSE_BROWSER)), start, at, i;
    if (!audio || !word(audio + AUDIO_PLAYING))
        return -1;
    if (word(audio + AUDIO_ITEM_FLAGS) & AUDIO_DATABASE_CHAPTERS) {
        if (apple_audio_chapters(audio, n) || !*n || apple_audio_chapter(audio, index, &start) || *index >= *n)
            return -1;
        return 0;
    }
    if (object || !count || !track || playing_track() != track)
        return -1;
    at = word(audio + AUDIO_POSITION);
    for (i = count; i > 1 && starts[i - 1] > at; i--)
        ;
    *index = i - 1;
    *n = count;
    return 0;
}

/* Apple has formatted the counter into the browse object's + 0x40: "Ch 3 of 12" over it while a chaptered item
 * plays. */
void on_np_counter(u32 *r)
{
    u32 index, n;
    char *q = (char *)(r[5] + BROWSE_COUNTER);
    counter_chapter = NONE;
    if (playing_chapter(r[5], &index, &n))
        return;
    counter_chapter = index;
    *q++ = 'C';
    *q++ = 'h';
    *q++ = ' ';
    q = put_number(q, index + 1, 1);
    *q++ = ' ';
    *q++ = 'o';
    *q++ = 'f';
    *q++ = ' ';
    q = put_number(q, n, 1);
    *q = 0;
}

/* Apple is asked for the elapsed time: a seek left waiting runs once its item has loaded; and when the playing
 * chapter differs from the one the counter shows, the browse object tells Now Playing the counter changed, and Now
 * Playing asks for it again. */
void on_np_elapsed(u32 *r)
{
    u32 browse = r[5], index, n;
    seek_pending(browse);
    if (playing_chapter(browse, &index, &n)) {
        if (counter_chapter == NONE)
            return;
        index = NONE;
    } else if (index == counter_chapter) {
        return;
    }
    counter_chapter = index;
    ((void (*)(u32, u32, u32))word(word(browse) + BROWSE_CHANGED))(browse, TYPE_STR, STR_COUNTER);
}

void rainbos_init(const struct rainbos_api *api)
{
    rb = api;
    if (api->minor < 8) {
        api->log("chapters: needs API 1.8");
        return;
    }
    chapters.title = api->register_string("Chapters");
    if (!chapters.title || api->add_option(RAINBOS_OPTION_CHAPTERS, &option))
        api->log("chapters: the core's tables are full");
}

#elif !defined(RAINBOS_MODEL_IPOD_4G_MONO) && !defined(RAINBOS_MODEL_IPOD_MINI_2G) && !defined(RAINBOS_MODEL_IPOD_4G_COLOR)
#error "chapters: no source for this model; build it with rainbos-tools' build_ext.py, which names the model"
#endif
