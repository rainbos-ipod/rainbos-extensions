/* Test extension for test_quick_scroll.py, ticket 0104. A hook at the end of Apple's list wheel handler 0x86670 writes
 * the list it moved to a mailbox in fast RAM, which the test's probes read: the list, its highlighted row, its row
 * count, how far it has scrolled, and the start of the highlighted row's text and the text of the row above it. The
 * first wheel event in each of the five browse lists also writes all the list's rows, as the list shows them, to
 * RainbOS\rows-<list>.txt, so the test knows the list's own order, when the list has no more than DUMP_ROWS. Music
 * also ends with Probe List, an extension's list of 40 rows through the core on Artists' screen, which must scroll as
 * the core shows it. The site is a research site that sdk/apple.ld does not name; the test adds it for its build
 * only. Not part of Quick Scroll. */

#include "rainbos.h"

typedef rainbos_u32 u32;

extern void *apple_current_volume(void);
extern int apple_open(void *vol, const char *path, int mode);
extern int apple_write(int fd, const void *buf, u32 len);
extern int apple_close(int fd);

/* Fast RAM that nothing uses, apple_fast_spare in the model's sdk/apple.ld: on the 4G mono 216 bytes the core's fast EQ
 * leaves unused (core/README.md). */
#define MB ((volatile u32 *)APPLE_LD(apple_fast_spare))
#define MB_LIST 0     /* the list's model ID */
#define MB_ROW 1      /* the highlighted row */
#define MB_ROWS 2     /* the row count */
#define MB_SCROLLED 3 /* pixels from the list's first row to the top of what shows */
#define MB_TEXT 4     /* 16 bytes of the highlighted row's text */
#define MB_ABOVE 8    /* 16 bytes of the row above's text */
#define TEXT_BYTES 16

#define LIST_VTABLE APPLE_LD(apple_list_vtable)
#define LIST_COMMANDER 0x14
#define LIST_MODEL 0x1c
#define LIST_CONTENT 0x58
#define LIST_VISIBLE 0x78
#define LIST_CURSOR 0x90
#define LIST_ROWS 0xa0
#define CURSOR_ROW 0x11c
#define COMMANDER_ROW_TEXT 0x68
#define TYPE_STR 0x53747220u

static const unsigned short models[] = {0x3301, 0x3302, 0x3303, 0x3304, 0x3305};
static const unsigned short row_ids[] = {0x3367, 0x336a, 0x336b, 0x336c, 0x336d};
#define LISTS (sizeof models / sizeof models[0])
#define DUMP_ROWS 4096
#define MUSIC_MENU APPLE_LD(apple_menu_music)
#define AUDIOBOOKS_ACTION RAINBOS_TAG_ID(APPLE_LD(apple_function_audiobooks))
#define PROBE_ROWS 40
static u32 dumped;

static u32 word(u32 a) { return *(volatile u32 *)a; }

static u32 method(u32 object, u32 slot) { return word(object) + word(word(object) + slot); }

static const char *row_text(u32 list, u32 id, u32 row)
{
    u32 commander = word(list + LIST_COMMANDER), out = 0;
    if (!((int (*)(u32, u32, u32, u32, u32 *))method(commander, COMMANDER_ROW_TEXT))(commander, TYPE_STR, id, row,
                                                                                      &out))
        return "";
    return out ? (const char *)out : "";
}

static void copy_text(volatile u32 *to, const char *text)
{
    unsigned char b[TEXT_BYTES] = {0};
    for (u32 i = 0; i < TEXT_BYTES && text[i]; i++)
        b[i] = (unsigned char)text[i];
    for (u32 i = 0; i < TEXT_BYTES / 4; i++)
        to[i] = b[4 * i] | b[4 * i + 1] << 8 | b[4 * i + 2] << 16 | (u32)b[4 * i + 3] << 24;
}

static void dump(u32 list, u32 which)
{
    static char path[] = "RainbOS\\rows-0000.txt";
    static char line[300];
    u32 rows = word(list + LIST_ROWS), id = row_ids[which], model = models[which];
    for (u32 i = 0; i < 4; i++)
        path[16 - i] = "0123456789abcdef"[(model >> (4 * i)) & 15];
    int fd = apple_open(apple_current_volume(), path, 2);
    if (fd < 0)
        return;
    for (u32 r = 0; r < rows; r++) {
        const char *t = row_text(list, id, r);
        u32 n = 0;
        while (t[n] && n < sizeof line - 2) {
            line[n] = t[n];
            n++;
        }
        line[n++] = '\n';
        apple_write(fd, line, n);
    }
    apple_close(fd);
}

void on_wheel_done(u32 *r)
{
    u32 list = r[4], model, which, cursor, row;
    if (word(list) != LIST_VTABLE)
        return;
    model = word(list + LIST_MODEL) & 0xffff;
    for (which = 0; which < LISTS && models[which] != model; which++)
        ;
    if (which == LISTS || !(cursor = word(list + LIST_CURSOR)))
        return;
    if (!(dumped & 1u << which) && word(list + LIST_ROWS) <= DUMP_ROWS) {
        dumped |= 1u << which;
        dump(list, which);
    }
    row = ((u32(*)(u32))method(cursor, CURSOR_ROW))(cursor);
    MB[MB_LIST] = model;
    MB[MB_ROW] = row;
    MB[MB_ROWS] = word(list + LIST_ROWS);
    MB[MB_SCROLLED] = word(list + LIST_VISIBLE) - word(list + LIST_CONTENT);
    copy_text(MB + MB_TEXT, row_text(list, row_ids[which], row));
    copy_text(MB + MB_ABOVE, row ? row_text(list, row_ids[which], row - 1) : "");
}

static const struct rainbos_api *rb;

/* Rows in no order, "Row 00 Kilo" and so on. */
static const char *probe_row(unsigned row)
{
    static const char *const words[] = {"Kilo", "Alpha", "Zulu", "Echo", "Mike", "Bravo", "Yankee", "Delta"};
    static char text[24] = "Row 00 ";
    u32 i = 7;
    text[4] = (char)('0' + row / 10);
    text[5] = (char)('0' + row % 10);
    for (const char *w = words[row % 8]; *w; w++)
        text[i++] = *w;
    text[i] = 0;
    return text;
}

static struct rainbos_list probe_list = {0, PROBE_ROWS, probe_row, 0, 0};

static int open_probe_list(u32 receiver, u32 nargs, u32 *argv, u32 *result)
{
    (void)receiver, (void)nargs, (void)argv, (void)result;
    rb->open_list(&probe_list);
    return 1;
}

void rainbos_init(const struct rainbos_api *api)
{
    unsigned open_id, label;
    rb = api;
    open_id = api->register_function(open_probe_list);
    label = api->register_string("Probe List");
    probe_list.title = label;
    if (open_id && label)
        api->add_menu_item(MUSIC_MENU, AUDIOBOOKS_ACTION, RAINBOS_TAG_ID(open_id), label);
    api->log("quick-scroll-probe: watching the list wheel");
}
