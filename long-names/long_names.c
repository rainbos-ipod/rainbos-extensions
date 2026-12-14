/* Long names: the highlighted row of a music list scrolls its name when it is too wide for the screen (ticket 0102).
 *
 * A list View such as Albums' 0x3302 is a count and then row templates. Apple's list loader puts a second template
 * at the list's +0x94 and its renderer draws the highlighted row with it. Playlists (0x3306) and two other lists
 * already have one: a copy of the row whose label is Apple's scrolling text view, class 0x3180, rather than the
 * plain one, class 0x1580, which ends a name that does not fit with an ellipsis. The scrolling view's record is the
 * plain one with four more words: the step interval, the pause at the start, the step and the gap before the name
 * comes round again. This gives the other music lists the same second template through the core's
 * replace_resource, as ipod-enhanced's menu_scroll does by rewriting the image.
 *
 * Apple's scrolling view runs the name past like a ticker: it pauses for 30% of the start pause after each 90% of
 * its width, and when the name and the gap have gone by, the name starts again from the right and pauses at the
 * start. Two hooks make the list rows' views, the ones that step 8 px with a 1.25 s start pause, stop with the end
 * of the name at the right edge, pause there and go back to the start, and pause longer partway. Now Playing's
 * views step 4 px after 5 s and are left alone. Nothing runs until a row is highlighted whose name does not fit:
 * then Apple's own timer steps it, and the hooks run at its steps. */

#include "rainbos.h"

typedef rainbos_u32 u32;

extern u32 apple_resource(u32 type, int id);

#define TYPE_VIEW 0x56696577u /* 'View' */
#define TYPE_STR 0x53747220u  /* 'Str ' */
#define LIST_TEMPLATE 0x1780u
#define PLAIN_TEXT 0x1580u
#define SCROLLING_TEXT 0x3180u
/* A record starts with a word giving the bytes after it: a list record is 80 bytes, a plain text one 88. */
#define LIST_RECORD_BYTES 80
#define PLAIN_BYTES 88
#define SCROLL_EXTRA 16
/* IDs no resource uses for the highlighted-row templates, one per list. */
#define FIRST_NEW_ID 0x6000
/* Apple's own timing on Playlists, which ipod-enhanced also uses: a step of 8 px every 140 ms, 1.25 s at the start,
 * and 25 px between the end of the name and its start coming round again, which the end pause makes unseen. */
#define STEP_MS 140
#define START_MS 1250
#define STEP_PX 8
#define GAP_PX 25
#if defined(RAINBOS_MODEL_IPOD_4G_COLOR)
#elif defined(RAINBOS_MODEL_IPOD_4G_MONO) || defined(RAINBOS_MODEL_IPOD_MINI_2G)
static const u32 timing[4] = {STEP_MS, START_MS, STEP_PX, 25};
#else
#error "long-names: no values for this model; build it with rainbos-tools' build_ext.py, which names the model"
#endif
/* The pause after each 90% of the row while the name goes by, ipod-enhanced's in place of Apple's 375 ms, and the
 * pause with the end of the name showing. */
#define PART_MS 840
#define END_MS 1250

#if defined(RAINBOS_MODEL_IPOD_4G_COLOR)
/* RetailOS 1.2.1 on the 4G Color already gives every music list a highlighted-row template whose label is the
 * scrolling view, with Playlists' timing, so no resource changes. Its scrolling view is simpler than 3.1.1's: it
 * steps the name past like a ticker with no pause partway, and its pause function times every pause, the one at
 * the start and any other the pause byte asks for, by the start pause as it is. Two hooks make a list row's view
 * stop with the end of the name at the right edge, pause there and go back to the start, and pause partway after
 * each 90% of its width as 3.1.1's does, for the same times as the 4G mono's. */

/* (view, frame): the view's frame, {top, left, bottom, right}, as 3.1.1's 0x9868c. */
extern void apple_view_frame(u32 view, int *frame);

/* A scrolling view's words, 3.1.1's moved by 0xd0. */
#define V_INTERVAL 0x1b0
#define V_START 0x1b4
#define V_STEP 0x1b8
#define V_OFFSET 0x1bc
#define V_TEXT 0x1c0
#define V_GAP 0x1c8
#define V_PAUSE_NEXT 0x1f4
#define WORD(view, at) (*(volatile int *)((view) + (at)))

void rainbos_init(const struct rainbos_api *api)
{
    api->log("long-names: the highlighted row of a music list stops at the end of a long name and returns to its "
             "start");
}

/* The list rows' views step 8 px every 140 ms with a 25 px gap; Now Playing's step 4 px. The start pause is not
 * tested: on_marquee_pause changes it. */
static int list_row(u32 view)
{
    return WORD(view, V_INTERVAL) == STEP_MS && WORD(view, V_STEP) == STEP_PX && WORD(view, V_GAP) == GAP_PX;
}

/* After a step, with r0 the view and r1 its offset, before Apple tests whether the name and gap have gone by: at
 * the end, stop there and pause; after the pause there, go back to the start, which pauses for the start pause.
 * Otherwise pause after each 90% of the width while more than the gap is left to show, as 3.1.1 does. */
void on_marquee_stepped(u32 *r)
{
    u32 view = r[0];
    if (!list_row(view))
        return;
    int frame[4];
    apple_view_frame(view, frame);
    int width = frame[3] - frame[1], text = WORD(view, V_TEXT), end = width - text;
    int stepped = (int)r[1], before = stepped + STEP_PX;
    if (end >= 0)
        return;
    if (before <= end) {
        r[1] = 0;
    } else if (stepped <= end) {
        r[1] = (u32)end;
    } else {
        u32 part = (u32)(width - width / 10), gone = (u32)-stepped;
        if (!part || text + stepped <= GAP_PX)
            return;
        while (gone >= part)
            gone -= part;
        if (gone >= STEP_PX)
            return;
    }
    WORD(view, V_OFFSET) = (int)r[1];
    *(volatile unsigned char *)(view + V_PAUSE_NEXT) = 1;
}

/* Where Apple loads the start pause to time a pause, r4 the view and its frame at sp + 4: make it the pause wanted
 * here, the start pause at the start, the end pause at the end and the partway pause anywhere else. */
void on_marquee_pause(u32 *r)
{
    u32 view = r[4];
    if (!list_row(view))
        return;
    const int *frame = (const int *)(RAINBOS_SP(r) + 4);
    int offset = WORD(view, V_OFFSET);
    WORD(view, V_START) = !offset ? START_MS : offset == frame[3] - frame[1] - WORD(view, V_TEXT) ? END_MS : PART_MS;
}

#elif defined(RAINBOS_MODEL_IPOD_4G_MONO) || defined(RAINBOS_MODEL_IPOD_MINI_2G)
/* Each list: its View and the ID of the row string its label shows. */
static const struct {
    u32 list, label;
    const char *name;
} lists[] = {
    {0x3301, 0x3367, "Songs"},   {0x3302, 0x336a, "Albums"},   {0x3303, 0x336b, "Composers"},
    {0x3304, 0x336c, "Artists"}, {0x3305, 0x336d, "Genres"},   {0x3307, 0x336f, "an album's songs"},
    {0x330f, 0x3374, "a playlist's songs"},
};
#define N_LISTS (sizeof lists / sizeof lists[0])

static const struct rainbos_api *rb;
static char note[96];

static void log2(const char *a, const char *b)
{
    char *p = note;
    while (*a && p < note + sizeof note - 1)
        *p++ = *a++;
    while (*b && p < note + sizeof note - 1)
        *p++ = *b++;
    *p = 0;
    rb->log(note);
}

static void copy(u32 *to, const u32 *from, u32 words)
{
    while (words--)
        *to++ = *from++;
}

/* The bytes a View holds: its count and each record's size word and the bytes it gives, or 0 if a record's size is
 * not whole words. */
static u32 view_bytes(const u32 *view)
{
    u32 at = 4;
    for (u32 i = 0; i < view[0]; i++) {
        u32 size = view[at / 4];
        if (size & 3 || size < 12 || size > 0x400)
            return 0;
        at += 4 + size;
    }
    return at;
}

/* Builds the list's new View and its highlighted-row template in a block of their own: the list as Apple's with a
 * second record, naming the template, and the template as the row with its label's record made scrolling. Returns
 * the block, or 0 when the list or its row are not as stock or there is no memory. */
static u32 *build(u32 n, const u32 **stock_list, u32 **new_list, u32 **template)
{
    const u32 *list = (const u32 *)apple_resource(TYPE_VIEW, lists[n].list);
    if (!list || list[0] != 1 || list[1] != LIST_RECORD_BYTES - 4 || list[2] != LIST_TEMPLATE)
        return 0;
    int row_id = (short)list[4];
    const u32 *row = (const u32 *)apple_resource(TYPE_VIEW, row_id);
    u32 row_bytes = row ? view_bytes(row) : 0;
    u32 *block = row_bytes ? rb->alloc(row_bytes + SCROLL_EXTRA + 4 + 2 * LIST_RECORD_BYTES) : 0;
    if (!block)
        return 0;

    u32 *t = block, at = 1, promoted = 0;
    t[0] = row[0];
    for (u32 i = 0, from = 1; i < row[0]; i++) {
        const u32 *r = row + from;
        u32 words = 1 + r[0] / 4;
        copy(t + at, r, words);
        if (r[3] == lists[n].label) {
            if (words * 4 != PLAIN_BYTES || r[1] != PLAIN_TEXT || r[2] != TYPE_STR) {
                rb->free(block);
                return 0;
            }
            t[at] += SCROLL_EXTRA;
            t[at + 1] = SCROLLING_TEXT;
            copy(t + at + words, timing, 4);
            at += 4;
            promoted++;
        }
        at += words;
        from += words;
    }
    if (promoted != 1) {
        rb->free(block);
        return 0;
    }

    u32 *l = t + at;
    l[0] = 2;
    copy(l + 1, list + 1, LIST_RECORD_BYTES / 4);
    copy(l + 1 + LIST_RECORD_BYTES / 4, list + 1, LIST_RECORD_BYTES / 4);
    l[1 + LIST_RECORD_BYTES / 4 + 3] = (FIRST_NEW_ID + n) & 0xffff;
    *stock_list = list;
    *new_list = l;
    *template = t;
    return block;
}

void rainbos_init(const struct rainbos_api *api)
{
    rb = api;
    u32 done = 0;
    for (u32 n = 0; n < N_LISTS; n++) {
        const u32 *stock_list;
        u32 *new_list, *template;
        u32 *block = build(n, &stock_list, &new_list, &template);
        if (!block) {
            log2("long-names: not as stock, left alone: ", lists[n].name);
            continue;
        }
        /* The template first: the list names it, and the core refuses an ID something already answers. */
        if (api->replace_resource(TYPE_VIEW, FIRST_NEW_ID + n, 0, template)
            || api->replace_resource(TYPE_VIEW, lists[n].list, stock_list, new_list)) {
            api->free(block);
            continue;
        }
        done++;
    }
    if (done == N_LISTS)
        api->log("long-names: the highlighted row scrolls a long name in Songs, Albums, Composers, Artists, Genres, "
                 "an album's songs and a playlist's songs");
    else if (done)
        api->log("long-names: the other lists scroll a long name");
    else
        api->log("long-names: no list changed");
}

/* A scrolling view's words, as apple.ld gives them. */
#define V_START 0xe4
#define V_STEP 0xe8
#define V_OFFSET 0xec
#define V_TEXT 0xf0
#define V_PAUSE_NEXT 0x124
#define WORD(view, at) (*(volatile int *)((view) + (at)))

static int list_row(u32 view)
{
    return WORD(view, V_START) == START_MS && WORD(view, V_STEP) == STEP_PX;
}

/* The offset that puts the end of the name at the right edge: the view's width, from the frame at sp + 4, less the
 * name's. Negative, since the view only scrolls a name wider than itself. */
static int end_offset(u32 view, u32 sp)
{
    const int *frame = (const int *)(sp + 4);
    return frame[3] - frame[1] - WORD(view, V_TEXT);
}

/* After a step: at the end, stop there and pause; after the pause there, go back to the start, which Apple pauses
 * at for the start pause because the offset is 0. */
void on_marquee_stepped(u32 *r)
{
    u32 view = r[4];
    if (!list_row(view))
        return;
    int stepped = (int)r[5], before = stepped + WORD(view, V_STEP), end = end_offset(view, RAINBOS_SP(r));
    if (before <= end) {
        WORD(view, V_OFFSET) = 0;
        *(volatile unsigned char *)(view + V_PAUSE_NEXT) = 1;
    } else if (stepped <= end) {
        WORD(view, V_OFFSET) = end;
        *(volatile unsigned char *)(view + V_PAUSE_NEXT) = 1;
    }
}

/* Apple times the pause as r0 * 3 / 10; give it an r0 that comes to the pause wanted. */
void on_marquee_pause(u32 *r)
{
    u32 view = r[4];
    if (!list_row(view))
        return;
    u32 ms = WORD(view, V_OFFSET) == end_offset(view, RAINBOS_SP(r)) ? END_MS : PART_MS;
    r[0] = (ms * 10 + 2) / 3;
}

#else
#error "long-names: no values for this model; build it with rainbos-tools' build_ext.py, which names the model"
#endif
