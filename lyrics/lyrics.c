/* Lyrics: a song whose file holds lyrics gets one more step on Now Playing (ticket
 * 0142). Select steps from the time bar to the scrubber and the rating; with Lyrics, the next Select shows the
 * lyrics on Apple's own show notes screen, as a podcast's second Select shows its description, and the Select after
 * that goes back to the time bar. A song without lyrics steps as stock.
 *
 * Now Playing's steps are bytecode. The rating's Select handler, script 0x7fb, ends in script 0x7ee, which shows the
 * time bar; the podcast's step, script 0x853, opens the show notes, screen 0x854 with view 0x3309, whose Select runs
 * 0x855 and whose idle timer, ten seconds, runs 0x855 too. This rewrites three operands in RAM so that the bytecode
 * calls this extension's functions there instead, each passing to Apple's script when there are no lyrics:
 *
 * - in 0x7fb, the call of 0x7ee: reads the playing song's lyrics and opens the show notes, or shows the time bar;
 * - in 0x855, the podcast test before going back: true for a podcast, as stock, and for a song's lyrics, so Select
 *   takes the podcast's way back to the time bar;
 * - in 0x856, the show notes' idle timer: does nothing for lyrics, which stay until Select or Menu.
 *
 * The show notes' lines come from a provider, 0x750fc, whose getters answer only for a podcast. Three hooks give a
 * song's title, length and lyrics as string objects of this extension's own; the release date line stays empty.
 * The lyrics are read from the file when the step opens and freed once the show notes have gone, at the music tick.
 * The design and findings are in README.md. */

#include "rainbos.h"

typedef rainbos_u32 u32;
typedef unsigned short u16;
typedef unsigned char u8;

extern int apple_current_volume(void);
extern int apple_open(int vol, const char *path, int mode);
extern int apple_read(int fd, void *buf, u32 len);
extern int apple_seek(int fd, u32 offset, int whence);
extern void apple_close(int fd);
extern int apple_find_global(u32 scope, u32 tagged_id, u32 *slot);
extern void apple_store_ref(u32 *slot, u32 value);
extern int apple_call(u32 scope, u32 function, u32 nargs, u32 *argv, u32 *result);
extern u32 apple_ms(void);

#define NIL 0x80000001u
#define FALSE 0xc0000000u
#define TRUE 0xc0000002u
#define SCOPE (*(volatile u32 *)APPLE_LD(apple_script_scope))
#define FUNCTION_CODE 0x34
#define NATIVE_OBJECT 0x2c

/* Scripts: the time bar, the show notes' step, their screen's on-enter handler, and their Select. Each model numbers
 * its scripts its own way, so the IDs come from its sdk/apple.ld; the comments here give 3.1.1's. */
#define F_TIME_BAR APPLE_LD(apple_function_time_bar)          /* 0x7ee */
#define F_SHOW_NOTES APPLE_LD(apple_function_show_notes)      /* 0x853 */
#define F_NOTES_SCREEN APPLE_LD(apple_function_notes_screen)  /* 0x854 */
#define F_NOTES_SELECT APPLE_LD(apple_function_notes_select)  /* 0x855 */
/* The screen controller, whose + 0x104 is the level showing, with its on-enter handler at + 8; and the browse
 * object, which plays and steps Now Playing. */
#define G_CONTROLLER APPLE_LD(apple_global_controller)        /* 0x99d */
#define G_BROWSE APPLE_LD(apple_global_browse)                /* 0x9ad */
#define M_PODCAST_TEST APPLE_LD(apple_member_podcast_test)    /* 0x139 */
#define CONTROLLER_LEVEL 0x104
#define LEVEL_ON_ENTER 8

/* The operands rewritten, by 3.1.1's image offset, each word as stock holds it, built from the model's IDs. 0x7fb's "3b 07 ee", push script 0x7ee, has
 * its operand at the start of the word at 0x1b9818. 0x855's "3b 09 ad 35 01 39", the browse object's member 0x139,
 * the podcast test, fills the word at 0x1bb5d4 and half the next, and becomes "3b id 06 00 03": the push of a
 * function, then a jump to the next instruction. 0x856's "3b 08 55", the timer's script, spans the words at
 * 0x1bb63c and 0x1bb640. */
#define RATING_DONE APPLE_LD(apple_script_rating_done)
#define RATING_DONE_STOCK (0x43390000u | (F_TIME_BAR & 0xff) << 8 | F_TIME_BAR >> 8)
#define NOTES_TEST APPLE_LD(apple_script_notes_test)
#define NOTES_TEST_STOCK (0x3500003bu | (G_BROWSE >> 8) << 8 | (G_BROWSE & 0xff) << 16)
#define NOTES_TEST_NEXT APPLE_LD(apple_script_notes_test_next)
#define NOTES_TEST_NEXT_STOCK (0x3a390000u | (M_PODCAST_TEST & 0xff) << 8 | M_PODCAST_TEST >> 8)
#define NOTES_TEST_NEXT_NEW 0x3a390300u
#define NOTES_TIMER APPLE_LD(apple_script_notes_timer)
#define NOTES_TIMER_STOCK (0x1027u | 0x3bu << 16 | (F_NOTES_SELECT >> 8) << 24)
#define NOTES_TIMER_NEXT APPLE_LD(apple_script_notes_timer_next)
#define NOTES_TIMER_NEXT_STOCK (0x02003a00u | (F_NOTES_SELECT & 0xff))
#define PATCHES 5

/* A word holding the preferences object, whose + 4 is the audio object, whose + 0x2a8 is the playing node. */
#define PREFS APPLE_LD(apple_preferences)
#define PREFS_AUDIO 4
#define AUDIO_PLAYING 0x2a8
#define NODE_TRACK 0x20
#define TRACK_LENGTH_MS 0x5c
#define TRACK_PATH 0xb0
#define PATH_CHARS 35
/* The browse object: + 0x28 the playing title, a count of UTF-16 units and the units; + 0x1999 set while a podcast
 * plays. The show notes' provider holds the browse object at + 0x14. */
#define BROWSE_TITLE 0x28
#ifdef RAINBOS_MODEL_IPOD_4G_COLOR
/* 1.2.1's browse object: both found in rainbow-emu with a podcast playing, the provider as the object whose + 0x14 is
 * the browse object, and the flag as the byte the podcast test's member reads. */
#define BROWSE_PODCAST 0x19e0
#define BROWSE_PROVIDER 0x19dc
#else
#define BROWSE_PODCAST 0x1999
#define BROWSE_PROVIDER 0x19b4
#endif
#define PROVIDER_BROWSE 0x14
#define TITLE_UNITS 128
/* The provider's lines. Each line's view measures its text only when the provider says the string changed, through
 * its vtable + 0x48, as Apple's 0xa0ae8 does when a track starts, and draws nothing while it measures empty. */
#define TYPE_STR 0x53747220u
#define PROVIDER_CHANGED 0x48
#define STR_TITLE APPLE_LD(apple_string_notes_title)   /* 3.1.1's 0x5001 */
#define STR_LENGTH APPLE_LD(apple_string_notes_length) /* 0x5002 */
#define STR_TEXT APPLE_LD(apple_string_notes_text)     /* 0x5004 */

#define READ 1
#define FROM_START (-1)
#define FROM_END 1
#define NONE (~0u)

/* The most lyrics shown, in bytes of UTF-8. The longest podcast description on the development player is 8,648
 * bytes, and the show notes open with that much as quickly as with a line. */
#define MAX_TEXT 8192
/* How long after the show notes have gone before the text is freed: Apple asks for it once more as they go. */
#define FREE_AFTER_MS 500

static const struct rainbos_api *rb;

/* The lyrics showing, and the string objects the show notes are given: each a word holding a UTF-8 pointer. */
static char *text;
static char title[3 * TITLE_UNITS + 1], length[16];
static u32 text_object, title_object, length_object;
/* Where a string object holds its UTF-8: + 0 on 3.1.1 (0xc3504), + 4 on 1.2.1 (0xe3018). Each getter's hook hands
 * Apple a stand-in this far before the word that holds the text. */
#ifdef RAINBOS_MODEL_IPOD_4G_COLOR
#define STRING_TEXT 4
#else
#define STRING_TEXT 0
#endif
static u32 controller, gone_since;

static u32 word(u32 address) { return *(volatile u32 *)address; }
static u32 byte(u32 address) { return *(volatile u8 *)address; }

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

/* Tells the show notes' title, length and text lines to measure their text again. */
static void lines_changed(u32 browse)
{
    static const u32 ids[] = {STR_TITLE, STR_LENGTH, STR_TEXT};
    u32 provider = browse ? word(browse + BROWSE_PROVIDER) : 0, vtable;
    if (!provider)
        return;
    vtable = word(provider);
    for (u32 i = 0; i < sizeof ids / sizeof ids[0]; i++)
        ((void (*)(u32, u32, u32))(vtable + word(vtable + PROVIDER_CHANGED)))(provider, TYPE_STR, ids[i]);
}

static int podcast_playing(u32 browse)
{
    return !browse || byte(browse + BROWSE_PODCAST);
}

/* Whether the show notes show this extension's text: lyrics are loaded, and what plays is no podcast, whose show
 * notes are Apple's. */
static int showing(u32 browse)
{
    return text && !podcast_playing(browse);
}

static void forget(void)
{
    rb->free(text);
    text = 0;
    gone_since = 0;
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

/* Text out, UTF-8 into [out, out_end), each line ending in one LF however the file ends it. */
static char *out, *out_end;
static u32 last_cr;

static int full(void) { return out >= out_end; }

/* One character. One that does not fit ends the text, so what came before it stays whole. */
static void put_char(u32 c)
{
    u32 n;
    if (c == '\n' && last_cr) {
        last_cr = 0;
        return;
    }
    last_cr = c == '\r';
    if (last_cr)
        c = '\n';
    else if (c < 0x20 && c != '\n')
        c = ' ';
    else if ((c >= 0xd800 && c < 0xe000) || c > 0x10ffff)
        c = 0xfffd;
    n = c < 0x80 ? 1 : c < 0x800 ? 2 : c < 0x10000 ? 3 : 4;
    if ((u32)(out_end - out) < n) {
        out_end = out;
        return;
    }
    if (n == 1) {
        *out++ = (char)c;
        return;
    }
    *out++ = (char)((0xf00u >> n) | c >> (6 * (n - 1)));
    while (--n)
        *out++ = (char)(0x80 | (c >> (6 * (n - 1)) & 0x3f));
}

/* Reading the file, through a small window. */
static int fd = -1;
static u32 window_at = NONE, window_len;
static u8 window[512];

static int byte_at(u32 at, u32 *v)
{
    u32 base = at & ~(u32)(sizeof window - 1);
    int got;
    if (base != window_at) {
        window_at = NONE;
        if (apple_seek(fd, base, FROM_START) < 0 || (got = apple_read(fd, window, sizeof window)) <= 0)
            return -1;
        window_at = base;
        window_len = (u32)got;
    }
    if (at - base >= window_len)
        return -1;
    *v = window[at - base];
    return 0;
}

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

/* Where the next byte comes from: the file from at to range_end, or a frame of an ID3 tag. */
static u32 at, range_end;

static int range_get(u32 *v)
{
    return at < range_end ? byte_at(at++, v) : -1;
}

/* UTF-8 from a source of bytes. A byte that neither starts nor continues a character as UTF-8 says is taken as
 * Latin-1, so a mislabelled file still shows. */
static void put_utf8(int (*next)(u32 *))
{
    u32 b, c, more, i, pending = NONE;
    while (!full()) {
        if (pending != NONE) {
            b = pending;
            pending = NONE;
        } else if (next(&b)) {
            return;
        }
        more = b >= 0xf0 && b < 0xf8 ? 3 : b >= 0xe0 && b < 0xf0 ? 2 : b >= 0xc0 && b < 0xe0 ? 1 : 0;
        if (!more) {
            put_char(b);
            continue;
        }
        c = b & (0x3f >> more);
        for (i = 0; i < more; i++) {
            if (next(&b)) {
                put_char(0xfffd);
                return;
            }
            if ((b & 0xc0) != 0x80) {
                pending = b;
                break;
            }
            c = c << 6 | (b & 0x3f);
        }
        put_char(i < more ? 0xfffd : c);
    }
}

/* MP4: moov/udta/meta/ilst/©lyr/data. */
#define BOX(a, b, c, d) ((u32)(a) << 24 | (u32)(b) << 16 | (u32)(c) << 8 | (u32)(d))

static int find_box(u32 from, u32 end, u32 kind, u32 *body, u32 *body_end)
{
    u32 size, k, high;
    while (from + 8 <= end) {
        u32 header = 8;
        if (be32(from, &size) || be32(from + 4, &k))
            return -1;
        if (size == 1) {
            if (be32(from + 8, &high) || high || be32(from + 12, &size))
                return -1;
            header = 16;
        } else if (!size) {
            size = end - from;
        }
        if (size < header || size > end - from)
            return -1;
        if (k == kind) {
            *body = from + header;
            *body_end = from + size;
            return 0;
        }
        from += size;
    }
    return -1;
}

static void mp4_lyrics(u32 size)
{
    static const u32 path[] = {BOX('m', 'o', 'o', 'v'), BOX('u', 'd', 't', 'a'), BOX('m', 'e', 't', 'a'),
                               BOX('i', 'l', 's', 't'), BOX(0xa9, 'l', 'y', 'r'), BOX('d', 'a', 't', 'a')};
    u32 b = 0, e = size, first, type;
    for (u32 i = 0; i < sizeof path / sizeof path[0]; i++) {
        if (find_box(b, e, path[i], &b, &e))
            return;
        /* iTunes's meta is a full box, with four bytes of version and flags before its children; QuickTime's is not. */
        if (path[i] == BOX('m', 'e', 't', 'a') && !be32(b, &first) && !first)
            b += 4;
    }
    /* data: a version byte and a 24-bit type, 1 for UTF-8; a locale; the text. */
    if (e - b < 8 || be32(b, &type) || (type & 0xffffff) != 1)
        return;
    at = b + 8;
    range_end = e;
    put_utf8(range_get);
}

/* ID3v2.3 and v2.4, read as a stream: with unsynchronisation on, a zero after 0xff is dropped. */
static u32 prev, unsync;

static int get(u32 *v)
{
    for (;;) {
        if (byte_at(at++, v))
            return -1;
        if (unsync && prev == 0xff && !*v) {
            prev = 0;
            continue;
        }
        prev = *v;
        return 0;
    }
}

static int get32(u32 *v, int syncsafe)
{
    u32 b, r = 0;
    for (u32 i = 0; i < 4; i++) {
        if (get(&b))
            return -1;
        r = syncsafe ? r << 7 | (b & 0x7f) : r << 8 | b;
    }
    *v = r;
    return 0;
}

/* The frame being read. When the whole tag is unsynchronised, as v2.3 does it, frame sizes count the bytes after
 * resynchronisation, so frame_left counts them; otherwise sizes are in the file's bytes, up to frame_end. */
static u32 frame_end, frame_left, frame_counted;

static int frame_get(u32 *v)
{
    if (frame_counted ? !frame_left : at >= frame_end)
        return -1;
    frame_left--;
    /* Unsynchronisation ends a frame whose last byte is 0xff with a zero, which get drops: it then reads past. */
    return get(v) || (!frame_counted && at > frame_end) ? -1 : 0;
}

static void frame_skip(u32 n)
{
    u32 v;
    if (!frame_counted && !unsync)
        at += n < frame_end - at ? n : frame_end - at;
    else
        while (n-- && !frame_get(&v))
            ;
}

/* A USLT frame's body: the encoding, a language, a descriptor, then the lyrics. Encodings: 0 Latin-1, 1 UTF-16
 * with a byte order mark, 2 UTF-16BE, 3 UTF-8. */
static void uslt(void)
{
    u32 encoding, a, b, big, wide;
    if (frame_get(&encoding) || encoding > 3)
        return;
    wide = encoding == 1 || encoding == 2;
    big = encoding == 2;
    frame_skip(3);
    for (;;) {
        if (frame_get(&a) || (wide && frame_get(&b)))
            return;
        if (!a && (!wide || !b))
            break;
    }
    if (encoding == 3) {
        put_utf8(frame_get);
        return;
    }
    if (encoding == 1) {
        if (frame_get(&a) || frame_get(&b))
            return;
        if (a == 0xfe && b == 0xff)
            big = 1;
        else if (a != 0xff || b != 0xfe)
            return;
    }
    while (!full() && !frame_get(&a)) {
        u32 unit, low, c;
        if (!wide) {
            put_char(a);
            continue;
        }
        if (frame_get(&b))
            return;
        c = unit = big ? a << 8 | b : b << 8 | a;
        if (unit >= 0xd800 && unit < 0xdc00) {
            if (frame_get(&a) || frame_get(&b))
                return;
            low = big ? a << 8 | b : b << 8 | a;
            c = low >= 0xdc00 && low < 0xe000 ? 0x10000 + ((unit - 0xd800) << 10) + (low - 0xdc00) : 0xfffd;
        }
        put_char(c);
    }
}

static void id3_lyrics(void)
{
    u32 head[10], end, version, flags, extended;
    unsync = prev = at = 0;
    for (u32 i = 0; i < 10; i++)
        if (get(&head[i]))
            return;
    if (head[0] != 'I' || head[1] != 'D' || head[2] != '3' || (head[3] != 3 && head[3] != 4))
        return;
    version = head[3];
    flags = head[5];
    end = 10 + ((head[6] & 0x7f) << 21 | (head[7] & 0x7f) << 14 | (head[8] & 0x7f) << 7 | (head[9] & 0x7f));
    /* v2.3 unsynchronises the whole tag, frame headers too; v2.4 marks each frame it unsynchronises. */
    unsync = frame_counted = version == 3 && (flags & 0x80);
    if (flags & 0x40) {
        if (get32(&extended, version == 4))
            return;
        frame_end = end;
        frame_left = version == 4 ? extended - 4 : extended;
        frame_skip(frame_left);
    }
    while (at + 10 <= end && out == text) {
        u32 id, size, f1, f2, start, tag_unsync = unsync;
        if (get32(&id, 0) || get32(&size, version == 4) || get(&f1) || get(&f2) || !(id >> 24))
            return;
        start = at;
        frame_left = size;
        frame_end = frame_counted ? end : start + size;
        if (frame_end > end)
            return;
        /* USLT, not compressed or encrypted. */
        if (id == BOX('U', 'S', 'L', 'T') && !(f2 & (version == 3 ? 0xc0 : 0x0c))) {
            unsync = tag_unsync || (version == 4 && ((f2 & 0x02) || (flags & 0x80)));
            prev = 0;
            frame_skip(f2 & (version == 3 ? 0x20 : 0x40) ? 1 : 0);
            if (version == 4 && (f2 & 0x01))
                frame_skip(4);
            uslt();
            unsync = tag_unsync;
        }
        if (frame_counted)
            frame_skip(frame_left);
        else
            at = start + size;
    }
}

/* The playing track. */
static u32 playing_track(void)
{
    u32 prefs = word(PREFS), audio = prefs ? word(prefs + PREFS_AUDIO) : 0;
    u32 node = audio ? word(audio + AUDIO_PLAYING) : 0;
    return node ? word(node + NODE_TRACK) : 0;
}

/* Opens the track's file, below iPod_Control\Music; kind is 3 for an MP3 and 4 for an MP4. */
static int open_track(u32 track, u32 *kind)
{
    char path[sizeof "iPod_Control\\Music\\" + PATH_CHARS], *q = path, e[3];
    const char *prefix = "iPod_Control\\Music\\";
    u32 n = 0;
    while (*prefix)
        *q++ = *prefix++;
    while (n < PATH_CHARS && (*q = (char)byte(track + TRACK_PATH + n)))
        q++, n++;
    *q = 0;
    if (n < 4 || byte(track + TRACK_PATH + n - 4) != '.')
        return -1;
    for (u32 i = 0; i < 3; i++)
        e[i] = (char)(byte(track + TRACK_PATH + n - 3 + i) | 0x20);
    if (e[0] == 'm' && e[1] == 'p' && e[2] == '3')
        *kind = 3;
    else if (e[0] == 'm' && (e[1] == '4' || e[1] == 'p') && (e[2] == 'a' || e[2] == 'b' || e[2] == '4' || e[2] == 'p'))
        *kind = 4;
    else
        return -1;
    window_at = NONE;
    fd = apple_open(apple_current_volume(), path, READ);
    return fd;
}

/* The show notes' first and third lines: the title, from the browse object, and the length. */
static void describe(u32 browse, u32 track)
{
    u32 units = *(volatile u16 *)(browse + BROWSE_TITLE), s, h, m;
    char *q;
    out = title;
    out_end = title + sizeof title - 1;
    last_cr = 0;
    for (u32 i = 0; i < units && i < TITLE_UNITS; i++)
        put_char(*(volatile u16 *)(browse + BROWSE_TITLE + 2 + 2 * i));
    *out = 0;
    s = udiv(word(track + TRACK_LENGTH_MS), 1000);
    h = udiv(s, 3600);
    m = udiv(s - 3600 * h, 60);
    q = length;
    if (h) {
        q = put_number(q, h, 1);
        *q++ = ':';
    }
    q = put_number(q, m, h ? 2 : 1);
    *q++ = ':';
    q = put_number(q, s - 3600 * h - 60 * m, 2);
    *q = 0;
    title_object = (u32)title;
    length_object = (u32)length;
}

/* Reads the playing song's lyrics. Returns 0 when it has some. */
static int load(u32 browse)
{
    u32 track = playing_track(), kind = 0;
    int size;
    forget();
    if (podcast_playing(browse) || !track || open_track(track, &kind) < 0)
        return -1;
    size = apple_seek(fd, 0, FROM_END);
    if (size > 0 && (text = rb->alloc(MAX_TEXT + 1))) {
        out = text;
        out_end = text + MAX_TEXT;
        last_cr = 0;
        if (kind == 4)
            mp4_lyrics((u32)size);
        else
            id3_lyrics();
        while (out > text && (out[-1] == '\n' || out[-1] == ' '))
            out--;
        *out = 0;
    }
    apple_close(fd);
    fd = -1;
    if (!text || !*text) {
        forget();
        return -1;
    }
    text_object = (u32)text;
    describe(browse, track);
    return 0;
}

/* In the rating's Select, in place of the time bar: the lyrics, when the song has any. */
static int rating_done(u32 receiver, u32 nargs, u32 *argv, u32 *result)
{
    (void)receiver, (void)result;
    u32 browse = native(G_BROWSE);
    controller = native(G_CONTROLLER);
    if (!load(browse)) {
        lines_changed(browse);
        call(F_SHOW_NOTES, 0, 0);
    } else
        call(F_TIME_BAR, nargs, argv);
    return 1;
}

/* In the show notes' Select, the podcast test: a song's lyrics go back the way a podcast's show notes do. */
static int notes_test(u32 receiver, u32 nargs, u32 *argv, u32 *result)
{
    u32 browse = native(G_BROWSE);
    (void)receiver, (void)nargs, (void)argv;
    *result = browse && (byte(browse + BROWSE_PODCAST) || showing(browse)) ? TRUE : FALSE;
    return 1;
}

/* The show notes' idle timer: lyrics stay. */
static int notes_timer(u32 receiver, u32 nargs, u32 *argv, u32 *result)
{
    (void)receiver, (void)result;
    if (!showing(native(G_BROWSE)))
        call(F_NOTES_SELECT, nargs, argv);
    return 1;
}

/* The show notes' getters, each about to pass its string object to 0xc3504 for the text. */
void on_notes_title(u32 *r)
{
    if (showing(word(r[5] + PROVIDER_BROWSE)))
        r[4] = (u32)&title_object - STRING_TEXT;
}

/* The length getter keeps the provider in r4 on 3.1.1; 1.2.1's loads r4 with a constant on the way to the site when
 * the episode has no length, which is always so for a song, and keeps the provider's string object, provider + 0x50,
 * in r5 (0x797e8). */
#ifdef RAINBOS_MODEL_IPOD_4G_COLOR
#define LENGTH_PROVIDER(r) ((r)[5] - 0x50)
#else
#define LENGTH_PROVIDER(r) ((r)[4])
#endif

void on_notes_length(u32 *r)
{
    if (showing(word(LENGTH_PROVIDER(r) + PROVIDER_BROWSE)))
        r[5] = (u32)&length_object - STRING_TEXT;
}

void on_notes_text(u32 *r)
{
    if (showing(word(r[4] + PROVIDER_BROWSE)))
        r[7] = (u32)&text_object - STRING_TEXT;
}

/* The music tick, a few times a second while something plays: frees the text once the show notes have gone. The
 * browse object is in r4 on 3.1.1 and in r5 on 1.2.1 (site_music_tick). */
#ifdef RAINBOS_MODEL_IPOD_4G_COLOR
#define MUSIC_TICK_BROWSE 5
#else
#define MUSIC_TICK_BROWSE 4
#endif
void on_music_tick(u32 *r)
{
    u32 level, now;
    if (!text || !controller)
        return;
    level = word(controller + CONTROLLER_LEVEL);
    if (level && word(level + LEVEL_ON_ENTER) == RAINBOS_TAG_ID(F_NOTES_SCREEN)) {
        gone_since = 0;
        return;
    }
    now = apple_ms() | 1;
    if (!gone_since)
        gone_since = now;
    else if (now - gone_since >= FREE_AFTER_MS) {
        forget();
        lines_changed(r[MUSIC_TICK_BROWSE]);
    }
}

void rainbos_init(const struct rainbos_api *api)
{
    u32 rating, test, timer;
    rb = api;
    if (api->minor < 4) {
        api->log("lyrics: needs API 1.4");
        return;
    }
    rating = api->register_function(rating_done);
    test = api->register_function(notes_test);
    timer = api->register_function(notes_timer);
    if (!rating || !test || !timer) {
        api->log("lyrics: the core's function table is full");
        return;
    }
    /* Each ID goes into the bytecode big-endian. */
    u32 words[PATCHES][3] = {
        {RATING_DONE, RATING_DONE_STOCK, (RATING_DONE_STOCK & ~0xffffu) | (rating >> 8 & 0xff) | (rating & 0xff) << 8},
        {NOTES_TEST, NOTES_TEST_STOCK, 0x0600003bu | (test >> 8 & 0xff) << 8 | (test & 0xff) << 16},
        {NOTES_TEST_NEXT, NOTES_TEST_NEXT_STOCK, NOTES_TEST_NEXT_NEW},
        {NOTES_TIMER, NOTES_TIMER_STOCK, (NOTES_TIMER_STOCK & 0xffffffu) | (timer >> 8 & 0xff) << 24},
        {NOTES_TIMER_NEXT, NOTES_TIMER_NEXT_STOCK, (NOTES_TIMER_NEXT_STOCK & ~0xffu) | (timer & 0xff)},
    };
    /* Check every word before writing any, so the bytecode is never half rewritten. */
    for (u32 i = 0; i < PATCHES; i++)
        if (api->patch_word(words[i][0], words[i][1], words[i][1])) {
            api->log("lyrics: Now Playing's scripts are not stock; lyrics left off");
            return;
        }
    for (u32 i = 0; i < PATCHES; i++)
        api->patch_word(words[i][0], words[i][1], words[i][2]);
}
