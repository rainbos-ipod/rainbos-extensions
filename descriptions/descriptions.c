/* Podcast Descriptions: 3.1.1 reads every episode's description (database kind 14) whole into a heap pool at each
 * import and never shows it. This keeps only where each description is in iTunesDB, gives the heap back, and adds
 * Description to Options on an episode that has one: a list of the description wrapped to rows, read from the file
 * when it opens and freed when it closes. Tickets 0133 and 0134 in the installer repository; the findings are
 * docs/research/podcasts-on-3-1-1.md (ticket 0051), and the design is in README.md.
 *
 * The importer switches on an mhod's kind at 0xb6c14. For kind 14 the hook records the track, the file offset of the
 * mhod's body and its length, and turns the kind into 0, which seeks past the body as for every kind 3.1.1 skips.
 * The track's description handle then stays as it is for a song with no description. */

#include "rainbos.h"

typedef rainbos_u32 u32;
typedef unsigned short u16;
typedef unsigned char u8;

extern int apple_current_volume(void);
extern int apple_open(int vol, const char *path, int mode);
extern int apple_read(int fd, void *buf, int len);
extern int apple_seek(int fd, int offset, int whence);
extern void apple_close(int fd);
extern int apple_file_tell(u32 file, u32 *position);
extern int apple_text_width(u32 zero, const char *text, const u32 *font, u32 style);
extern u32 apple_browse_list(u32 manager);
extern u32 apple_play_order(u32 manager);
extern u32 apple_browse_nth(u32 list, u32 order, u32 filter, u32 i);
extern int apple_browse_keep(u32 manager, u32 node);
extern void apple_hold_pools(u32 db);
extern void apple_release_pools(u32 db);

#define KIND_DESCRIPTION 14
#define KIND_SKIPPED 0
#define SP_HEADER_LEN 0x410
#define SP_LEN 0x414
#define STREAM_SWAPPED 0x83
/* The manager's database and browse filter, a list's root entry and the track count it holds, and a node's track
 * record. */
#define MANAGER_DB 0xa70
#define MANAGER_FILTER 0xa78
#define LIST_ROOT 0x24
#define ROOT_TRACKS 0x2e
#define NODE_TRACK 0x20
#define DB_PATH "iPod_Control\\iTunes\\iTunesDB"
#define READ 1
#define FROM_START (-1)
/* A string mhod's body: its encoding, 1 for UTF-16LE and 2 for UTF-8, the text's length in bytes, two more words,
 * then the text. */
#define STRING_HEADER 16
#define UTF16 1
#define UTF8 2
/* The longest description read, in bytes of the file; the development player's longest is 8,648. */
#define MAX_TEXT 32768
/* The font Apple's list rows measure their text with, and the width a row's text has left of the arrow and the
 * scroll bar, in pixels, measured in rainbow-emu. */
static const u32 LIST_FONT[2] = {0x271614, 0x27147c};
#define ROW_WIDTH 120
#define ROW_BYTES 128
#define TABLE_START 32

static const struct rainbos_api *rb;

/* Each description the import found: the track record, the file offset of the mhod's body, and its length. */
struct place {
    u32 track, offset, length;
};
static struct place *table;
static u32 table_len, table_cap;

/* The open list: the cleaned text, with '\n' between paragraphs, and each row's start in it, with one more entry
 * for the end. */
static char *text;
static u32 *starts;
static char row[ROW_BYTES + 1];

static u32 word(u32 address) { return *(volatile u32 *)address; }

/* An import reads the tracks again, and the records the table names go with the old database. */
void on_import_tracks(u32 *r)
{
    (void)r;
    rb->free(table);
    table = 0;
    table_len = table_cap = 0;
}

static int grow(void)
{
    u32 cap = table_cap ? 2 * table_cap : TABLE_START;
    struct place *t;
    if (table_len < table_cap)
        return 1;
    t = rb->alloc(cap * sizeof *t);
    if (!t)
        return 0;
    for (u32 i = 0; i < table_len; i++)
        t[i] = table[i];
    rb->free(table);
    table = t;
    table_cap = cap;
    return 1;
}

/* An mhod's kind in r0. A description is recorded and skipped; if the table has no room, or the database is
 * big-endian, it is read as stock reads it. */
void on_import_kind(u32 *r)
{
    u32 sp = RAINBOS_SP(r), length = word(sp + SP_LEN) - word(sp + SP_HEADER_LEN), at[2];
    if (r[0] != KIND_DESCRIPTION || *(volatile u8 *)(r[7] + STREAM_SWAPPED))
        return;
    if (length > STRING_HEADER) {
        if (apple_file_tell(word(r[7]), at) || at[1] || !grow())
            return;
        table[table_len].track = r[4];
        table[table_len].offset = at[0];
        table[table_len].length = length;
        table_len++;
    }
    r[0] = KIND_SKIPPED;
}

/* The held row's track, found as Apple's add of a row, 0x472f0, finds it: the row-th node of the browse list, in
 * its play order, that the browse filter keeps. */
static u32 held_track(u32 manager, int i)
{
    u32 list = apple_browse_list(manager), order, filter, count, db, node, track = 0;
    if (i < 0 || !list || !word(list + LIST_ROOT))
        return 0;
    order = apple_play_order(manager);
    filter = *(volatile u8 *)(manager + MANAGER_FILTER);
    count = *(volatile u16 *)(word(list + LIST_ROOT) + ROOT_TRACKS);
    db = word(manager + MANAGER_DB);
    apple_hold_pools(db);
    for (u32 n = 0; n < count && (node = apple_browse_nth(list, order, filter, n)); n++)
        if (apple_browse_keep(manager, node) && i-- == 0) {
            track = word(node + NODE_TRACK);
            break;
        }
    apple_release_pools(db);
    return track;
}

/* The held row's description, or 0. */
static const struct place *held(u32 manager, int i)
{
    u32 track = table_len ? held_track(manager, i) : 0;
    for (u32 n = 0; track && n < table_len; n++)
        if (table[n].track == track)
            return &table[n];
    return 0;
}

/* Cleaning. HTML tags go: <br>, <p>, </p>, <div>, </div> and <li> end a paragraph, every other tag leaves nothing;
 * a tag is '<' followed by a letter, '/' or '!', up to '>'. &amp;, &lt;, &gt;, &quot;, &apos;, &nbsp; and numeric
 * entities become their character. Line breaks in the text end a paragraph. Runs of spaces become one, and empty
 * paragraphs go. */
struct out {
    char *p;
    int space, para;
};

static void put_char(struct out *o, u32 c)
{
    if (c == ' ' || c == '\t' || c == 0xa0) {
        o->space = 1;
        return;
    }
    if (c == '\n' || c == '\r') {
        o->para = 1;
        return;
    }
    if (c < 0x20)
        return;
    if (o->para && o->p != text)
        *o->p++ = '\n';
    else if (o->space && o->p != text && o->p[-1] != '\n')
        *o->p++ = ' ';
    o->space = o->para = 0;
    if (c >= 0xd800 && c < 0xe000)
        c = '?';
    if (c < 0x80) {
        *o->p++ = (char)c;
    } else if (c < 0x800) {
        *o->p++ = (char)(0xc0 | c >> 6);
        *o->p++ = (char)(0x80 | (c & 0x3f));
    } else {
        *o->p++ = (char)(0xe0 | (c >> 12 & 0xf));
        *o->p++ = (char)(0x80 | (c >> 6 & 0x3f));
        *o->p++ = (char)(0x80 | (c & 0x3f));
    }
}

static u32 lower(u32 c) { return c >= 'A' && c <= 'Z' ? c + 32 : c; }

static int is(const u32 *name, u32 n, const char *s)
{
    u32 i = 0;
    for (; i < n && s[i]; i++)
        if (name[i] != (u8)s[i])
            return 0;
    return i == n && !s[i];
}

/* The units of the description, decoded to code points. */
struct source {
    const u8 *p, *end;
    int utf16;
};

static u32 next(struct source *s)
{
    u32 c;
    if (s->p >= s->end)
        return 0;
    if (s->utf16) {
        if (s->end - s->p < 2)
            return s->p = s->end, 0;
        c = s->p[0] | s->p[1] << 8;
        s->p += 2;
        return c ? c : ' ';
    }
    c = *s->p++;
    if (c >= 0xc0 && c < 0xe0 && s->p < s->end)
        c = (c & 0x1f) << 6 | (*s->p++ & 0x3f);
    else if (c >= 0xe0 && c < 0xf0 && s->end - s->p >= 2)
        c = (c & 0xf) << 12 | (s->p[0] & 0x3f) << 6 | (s->p[1] & 0x3f), s->p += 2;
    else if (c >= 0x80)
        c = '?';
    return c ? c : ' ';
}

static void clean(struct source *s, struct out *o)
{
    u32 c;
    while ((c = next(s))) {
        if (c == '<') {
            struct source peek = *s;
            u32 n = 0, name[8], d = lower(next(&peek)), named = 0;
            if ((d >= 'a' && d <= 'z') || d == '/' || d == '!') {
                for (; d && d != '>'; d = lower(next(&peek)))
                    if (!named && n < 8 && ((d >= 'a' && d <= 'z') || (d == '/' && !n)))
                        name[n++] = d;
                    else
                        named = 1;
            }
            if (d == '>') {
                if (is(name, n, "br") || is(name, n, "p") || is(name, n, "/p") || is(name, n, "div") ||
                    is(name, n, "/div") || is(name, n, "li"))
                    o->para = 1;
                *s = peek;
                continue;
            }
        }
        if (c == '&') {
            struct source peek = *s;
            u32 n = 0, name[8], d, value = 0;
            while ((d = next(&peek)) && d != ';' && n < 8)
                name[n++] = d;
            if (d == ';') {
                if (is(name, n, "amp"))
                    value = '&';
                else if (is(name, n, "lt"))
                    value = '<';
                else if (is(name, n, "gt"))
                    value = '>';
                else if (is(name, n, "quot"))
                    value = '"';
                else if (is(name, n, "apos"))
                    value = '\'';
                else if (is(name, n, "nbsp"))
                    value = ' ';
                else if (n > 1 && name[0] == '#')
                    for (u32 i = 1; i < n && name[i] >= '0' && name[i] <= '9'; i++)
                        value = value * 10 + name[i] - '0';
            }
            if (value && value < 0x10000) {
                *s = peek;
                c = value;
            }
        }
        put_char(o, c);
    }
}

/* Wrapping: a row takes whole words, separated by a space, while they fit; a word wider than a row is cut where it
 * stops fitting. Returns the rows, and fills starts if it is given. */
static u32 utf8_len(u8 c) { return c < 0x80 ? 1 : c < 0xe0 ? 2 : 3; }

static int width(const char *from, u32 bytes)
{
    char buf[ROW_BYTES + 1];
    u32 i;
    if (bytes > ROW_BYTES)
        return ROW_WIDTH + 1;
    for (i = 0; i < bytes; i++)
        buf[i] = from[i];
    buf[i] = 0;
    return apple_text_width(0, buf, LIST_FONT, 0);
}

static u32 wrap(u32 *out)
{
    const char *p = text;
    u32 rows = 0;
    while (*p) {
        const char *start = p, *end = p;
        if (out)
            out[rows] = (u32)(p - text);
        for (;;) {
            const char *w = end;
            while (*w == ' ')
                w++;
            const char *e = w;
            while (*e && *e != ' ' && *e != '\n')
                e++;
            if (e == w || width(start, (u32)(e - start)) <= ROW_WIDTH) {
                end = e;
                if (!*e || *e == '\n' || e == w)
                    break;
                continue;
            }
            if (end == start) {
                /* One word wider than a row: as many characters as fit, and at least one. */
                e = start + utf8_len((u8)*start);
                while (*e && *e != ' ' && *e != '\n' &&
                       width(start, (u32)(e + utf8_len((u8)*e) - start)) <= ROW_WIDTH)
                    e += utf8_len((u8)*e);
                end = e;
            }
            break;
        }
        rows++;
        p = end;
        while (*p == ' ' || *p == '\n')
            p++;
    }
    if (out)
        out[rows] = (u32)(p - text);
    return rows;
}

static void forget(void)
{
    rb->free(text);
    rb->free(starts);
    text = 0;
    starts = 0;
}

static const char *row_text(unsigned i)
{
    u32 from = starts[i], to = starts[i + 1], n = 0;
    while (to > from && (text[to - 1] == ' ' || text[to - 1] == '\n'))
        to--;
    for (; from < to && n < ROW_BYTES; n++)
        row[n] = text[from++];
    row[n] = 0;
    return row;
}

static void closed(void)
{
    forget();
}

static struct rainbos_list description = {0, 0, row_text, 0, closed};

/* Reads the description from iTunesDB, cleans it and wraps it. Returns the rows, or 0. */
static u32 load(const struct place *at)
{
    u32 head[STRING_HEADER / 4], bytes, rows = 0;
    u8 *raw = 0;
    int fd = apple_open(apple_current_volume(), DB_PATH, READ);
    if (fd < 0)
        return 0;
    if (apple_seek(fd, (int)at->offset, FROM_START) == (int)at->offset &&
        apple_read(fd, head, STRING_HEADER) == STRING_HEADER && (head[0] == UTF16 || head[0] == UTF8)) {
        bytes = head[1];
        if (bytes > at->length - STRING_HEADER)
            bytes = at->length - STRING_HEADER;
        if (bytes > MAX_TEXT)
            bytes = MAX_TEXT;
        raw = rb->alloc(bytes + 1);
        if (raw && apple_read(fd, raw, (int)bytes) != (int)bytes)
            bytes = 0;
    }
    apple_close(fd);
    if (raw && bytes && (text = rb->alloc(bytes / 2 * 3 + bytes + 1))) {
        struct source s = {raw, raw + bytes, head[0] == UTF16};
        struct out o = {text, 0, 0};
        clean(&s, &o);
        *o.p = 0;
        rows = wrap(0);
        if (rows && (starts = rb->alloc((rows + 1) * sizeof *starts)))
            wrap(starts);
        else
            rows = 0;
    }
    rb->free(raw);
    if (!rows)
        forget();
    return rows;
}

static const char *option_text(u32 manager, int i)
{
    return held(manager, i) ? "Description" : 0;
}

static int option_choose(u32 manager, int i)
{
    const struct place *at = held(manager, i);
    forget();
    if (!at || !(description.rows = load(at)))
        return -1;
    if (rb->open_list(&description)) {
        forget();
        return -1;
    }
    return 0;
}

static const struct rainbos_option option = {option_text, option_choose};

void rainbos_init(const struct rainbos_api *api)
{
    rb = api;
    description.title = api->register_string("Description");
    if (!description.title || api->add_option(RAINBOS_OPTION_DESCRIPTION, &option))
        api->log("descriptions: the core's tables are full");
}
