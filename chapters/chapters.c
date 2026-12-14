/* Chapters: holding Select on an episode, a book or a song with chapters opens Options with a Chapters row, which
 * lists the chapters by start time and name; choosing one plays from its start. Ticket 0136,
 * on ticket 0135's findings (rainbos-4g's docs/research/podcasts-on-3-1-1.md, the database chapter object); the
 * design is in README.md.
 *
 * Two kinds of chapters: a database list (kind 17), which the importer keeps as an object at track + 0xa8 and whose
 * count, starts and names Apple's own calls give; and an AAC file's chapter track, a QuickTime text track whose
 * starts 3.1.1 reads for Now Playing and whose names it never reads. For those this reads the file: the chapter
 * track's sample times and where each sample, a title, lies, and then each title as its row draws.
 *
 * While an item with chapters plays, Now Playing's counter at the top left reads the chapter, "Ch 3 of 12", instead
 * of the item's place in its queue (ticket 0141). Apple's own calls give the playing chapter and the count for both
 * kinds. Apple asks for the counter's text only as Now Playing builds it, so at each elapsed-time lookup, about six a
 * second, this redraws the counter when the chapter has changed, and Apple asks again. */

#if defined(RAINBOS_MODEL_IPOD_4G_MONO) || defined(RAINBOS_MODEL_IPOD_MINI_2G) || defined(RAINBOS_MODEL_IPOD_4G_COLOR)

#include "rainbos.h"

typedef rainbos_u32 u32;
typedef unsigned short u16;
typedef unsigned char u8;
typedef unsigned long long u64;

extern int apple_current_volume(void);
extern int apple_open(int vol, const char *path, int mode);
extern int apple_read(int fd, void *buf, u32 len);
extern int apple_seek(int fd, u32 offset, int whence);
extern void apple_close(int fd);
extern u32 apple_browse_list(u32 manager);
extern u32 apple_play_order(u32 manager);
extern int apple_browse_keep(u32 manager, u32 node);
extern void apple_hold_pools(u32 db);
extern void apple_release_pools(u32 db);
extern u32 apple_chapter_count(u32 object);
extern u32 apple_chapter_start(u32 object, u32 n);
extern int apple_chapter_name(u32 object, u32 ms, u32 tag, u32 zero, u32 bytes, u16 *buf);
extern void apple_play_row(u32 manager, int row);
extern void apple_play_seek(u32 audio, u32 ms);
extern u32 apple_browse_nth(u32 list, u32 order, u32 filter, u32 i);
extern int apple_find_global(u32 scope, u32 tagged_id, u32 *slot);
extern void apple_store_ref(u32 *slot, u32 value);
extern int apple_call(u32 scope, u32 function, u32 nargs, u32 *argv, u32 *result);
extern int apple_audio_chapters(u32 audio, u32 *count);
extern int apple_audio_chapter(u32 audio, u32 *index, u32 *start);
extern void apple_view_invalidate(u32 view);
extern int apple_view_shown(u32 view);

#define NIL 0x80000001u
#define SCOPE (*(volatile u32 *)APPLE_LD(apple_script_scope))
#define FUNCTION_CODE 0x34
/* The main menu's Now Playing item's action. */
#define F_NOW_PLAYING APPLE_LD(apple_function_now_playing) /* 3.1.1's 0x7dc */

/* A word holding the preferences object, whose + 4 is the audio object. */
#define PREFS APPLE_LD(apple_preferences)
/* Now Playing's counter: its string ID, the provider's buffer for it, and where, inside the provider, the view asking
 * for it is. */
#define STR_COUNTER APPLE_LD(apple_string_np_counter) /* 3.1.1's 0x3326 */
#define PROVIDER_COUNTER 0x1480
#define SP_VIEW 0x428
#define SDRAM 0x10000000u
/* The audio object's flags: this bit is set while the playing track's chapters are a database list. */
#define AUDIO_FLAGS 0x2ac
#define AUDIO_DATABASE_CHAPTERS 0x20000000u
#define VIEW_STRING 0x1c
#define NONE (~0u)

#define MANAGER_DB 0xa70
#define MANAGER_FILTER 0xa78
#define PREFS_AUDIO 4
#define AUDIO_PLAYING 0x2a8
#define LIST_ROOT 0x24
#define ROOT_TRACKS 0x2e
#define NODE_TRACK 0x20
#define TRACK_CHAPTERS 0xa8
#define TRACK_PATH 0xb0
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
static u32 held_manager;
static int held_row;
static u32 track;
static u32 object;
static u32 count;
static u32 *starts, *offsets, *sizes;
static char path[sizeof "iPod_Control\\Music\\" + PATH_CHARS];
static char text[TEXT_BYTES];
static u32 failed = ~0u;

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

/* The track of a row of the browse list: the row-th node it keeps, walked as Apple's add of a row walks it. */
static u32 row_track(u32 manager, int row)
{
    u32 list = apple_browse_list(manager), db = word(manager + MANAGER_DB), found = 0, n, order, filter, node;
    if (row < 0 || !list || !word(list + LIST_ROOT) || !db)
        return 0;
    n = *(volatile u16 *)(word(list + LIST_ROOT) + ROOT_TRACKS);
    order = apple_play_order(manager);
    filter = *(volatile u8 *)(manager + MANAGER_FILTER);
    apple_hold_pools(db);
    for (u32 i = 0; i < n; i++) {
        if (!(node = apple_browse_nth(list, order, filter, i)))
            break;
        if (apple_browse_keep(manager, node) && !row--) {
            found = word(node + NODE_TRACK);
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

static int fill(u32 at)
{
    int got;
    at &= ~(u32)(sizeof window - 1);
    if (at == window_at)
        return 0;
    window_at = ~0u;
    if (apple_seek(fd, at, FROM_START) < 0 || (got = apple_read(fd, window, sizeof window)) <= 0)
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

/* The chapters of the held row's track, read again when the track changes. */
static void load(u32 manager, int row)
{
    u32 t = row_track(manager, row), at = 0, moov, moov_end;
    int size;
    if (t == track && t)
        return;
    track = t;
    object = 0;
    count = 0;
    forget_table();
    if (!t)
        return;
    if ((object = word(t + TRACK_CHAPTERS))) {
        count = apple_chapter_count(object);
        if (count > MAX_CHAPTERS * 64)
            count = 0;
        return;
    }
    if (!mp4_path() || open_track_file() < 0)
        return;
    size = apple_seek(fd, 0, FROM_END);
    if (size > 0 && !find_box(&at, (u32)size, BOX('m', 'o', 'o', 'v'), &moov, &moov_end))
        count = read_table(moov, moov_end);
    if (!count)
        forget_table();
    close_track_file();
}

static u32 chapter_start(u32 row)
{
    return object ? apple_chapter_start(object, row + 1) : starts[row];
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
        u16 units[1 + NAME_UNITS];
        units[0] = 0;
        if (!apple_chapter_name(object, chapter_start(row), TAG_NAME, 0, sizeof units, units))
            for (u32 i = 1; i <= units[0] && i <= NAME_UNITS; i++)
                q = put_unit(q, end, units[i]);
    } else if (open_track_file() >= 0) {
        q = put_sample(q, end, row);
        close_track_file();
    }
    *q = 0;
    return text;
}

/* Plays the held track from the chapter's start: from where it is if it plays, else started as Select starts it. */
static void choose_chapter(unsigned row)
{
    u32 prefs = word(held_manager), audio = prefs ? word(prefs + PREFS_AUDIO) : 0, playing;
    u32 ms = chapter_start(row);
    if (!audio)
        goto fail;
    playing = word(audio + AUDIO_PLAYING);
    if (!playing || word(playing + NODE_TRACK) != track) {
        apple_play_row(held_manager, held_row);
        playing = word(audio + AUDIO_PLAYING);
        if (!playing || word(playing + NODE_TRACK) != track)
            goto fail;
    }
    apple_play_seek(audio, ms);
    rb->close_list();
    rb->close_list();
    call(F_NOW_PLAYING);
    return;
fail:
    failed = row;
    rb->redraw_row(row);
}

static struct rainbos_list chapters = {0, 0, chapter_text, choose_chapter, 0};

static const char *option_text(u32 manager, int row)
{
    load(manager, row);
    return count ? "Chapters" : 0;
}

static int option_choose(u32 manager, int row)
{
    load(manager, row);
    if (!count)
        return -1;
    held_manager = manager;
    held_row = row;
    failed = ~0u;
    chapters.rows = count;
    return rb->open_list(&chapters);
}

static const struct rainbos_option option = {option_text, option_choose};

/* The counter view of the provider that last formatted it, and the chapter it shows, or NONE. */
static u32 counter_view, counter_provider, counter_chapter = NONE;

/* The playing chapter, from 0, and the count, when what plays has chapters. For a chapter track Apple's table
 * holds one start more than the file has chapters, after the last, so its count is one more. */
static int playing_chapter(u32 *index, u32 *n)
{
    u32 prefs = word(PREFS), audio = prefs ? word(prefs + PREFS_AUDIO) : 0, start;
    if (!audio || apple_audio_chapters(audio, n))
        return -1;
    if (!(word(audio + AUDIO_FLAGS) & AUDIO_DATABASE_CHAPTERS) && *n)
        --*n;
    if (!*n || apple_audio_chapter(audio, index, &start) || *index >= *n)
        return -1;
    return 0;
}

/* Apple has formatted the counter at r5, which holds 64 bytes: "Ch 3 of 12" over it while a chaptered item plays. */
void on_np_counter(u32 *r)
{
    u32 view = word(RAINBOS_SP(r) + SP_VIEW), index, n;
    char *q = (char *)r[5];
    if (view >> 25 != SDRAM >> 25 || *(volatile u16 *)(view + VIEW_STRING) != STR_COUNTER)
        return;
    counter_view = view;
    counter_provider = r[5] - PROVIDER_COUNTER;
    counter_chapter = NONE;
    if (playing_chapter(&index, &n))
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

/* Apple answers the elapsed time: redraws the counter, which asks for its text again, when the chapter differs from
 * the one it shows. */
void on_np_elapsed(u32 *r)
{
    u32 index, n;
    if (!counter_view || r[5] != counter_provider || playing_chapter(&index, &n) || index == counter_chapter)
        return;
    if (*(volatile u16 *)(counter_view + VIEW_STRING) == STR_COUNTER && apple_view_shown(counter_view)) {
        counter_chapter = index;
        apple_view_invalidate(counter_view);
    }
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

#elif !defined(RAINBOS_MODEL_IPOD_VIDEO_5G) && !defined(RAINBOS_MODEL_IPOD_VIDEO_5_5G)
#error "chapters: no source for this model; build it with rainbos-tools' build_ext.py, which names the model"
#endif
