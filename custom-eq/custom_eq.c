/* Custom EQ: a Custom preset in Settings > EQ whose five bands a person sets on a Custom EQ list in Settings.
 * Ticket 0073; the design is in README.md.
 *
 * Apple's EQ applies a preset as up to five filter numbers into a table of 40-byte filter records. This copies
 * Apple's 55 records into a table of its own, appends a peaking record for each band at each gain, and points
 * Apple's table word and count at it, so Apple's loader and the core's pre-cut treat the bands as any preset's
 * stages. The Custom preset is a node in Apple's preset list, added after each library load, whose filter numbers
 * are the records for the five gains. Apple applies it as it applies its own presets, by name, and reapplies it at
 * each track start. The gains live in RainbOS\customeq.set. */

#include "rainbos.h"
#include "records.h"

typedef rainbos_u32 u32;
typedef unsigned short u16;

extern void *apple_current_volume(void);
extern int apple_open(void *vol, const char *path, int mode);
extern int apple_read(int fd, void *buf, u32 len);
extern int apple_write(int fd, const void *buf, u32 len);
extern int apple_close(int fd);
extern u32 apple_eq_preset_add(u32 library, const u16 *preset);
extern u32 apple_eq_preset_find(u32 library, const u16 *name);
extern int apple_eq_preset_choose(u32 library, const u16 *name, u32 zero);

#define OPEN_READ 1
#define OPEN_WRITE 2
/* GPIO C2 is low on FireWire power and D3 high on USB power; the core writes nothing then, and nor does this. */
#define GPIOC_INPUT (*(volatile u32 *)0x6000d038)
#define GPIOD_INPUT (*(volatile u32 *)0x6000d03c)
/* A model whose pins differ says how to read them in its rainbos.h. */
#ifndef RAINBOS_EXTERNAL_POWER
#define RAINBOS_EXTERNAL_POWER() (!(GPIOC_INPUT & 0x04) || (GPIOD_INPUT & 0x08))
#endif

/* Apple's 4G filter table, its count and the RAM word the loader reads the table's address from. */
#define APPLE_TABLE APPLE_LD(apple_eq_filters)
#define APPLE_RECORDS 55
#define TABLE_WORD (*(volatile u32 *)APPLE_LD(apple_eq_filter_table))
#define COUNT_WORD (*(volatile u32 *)APPLE_LD(apple_eq_filter_count))
#define RECORD_WORDS 10
#define RECORDS (APPLE_RECORDS + BANDS * BAND_RECORDS)

/* A preset as 0xbaa5c takes it: a counted UTF-16 name at + 2 and ten values at + 0x204, each 100 times a filter
 * number. The node holds a copy of it from + 0x1a and the values again at + 6; this keeps both up to date. */
#define PRESET_BYTES 0x218
#define PRESET_NAME 2
#define PRESET_VALUES 0x204
#define NODE_PRESET 0x1a
#define NODE_VALUES 6
#define VALUE_SCALE 100
/* The library's player object, which holds the current preset's name at + 0x14. */
#define LIBRARY_PLAYER 4
#define PLAYER_PRESET_NAME 0x14
/* Apple's Preferences, which the library mirrors from + 8: the chosen EQ preset is a counted UTF-16 name at file
 * offset 0x8ea. The first library load makes the player before the core loads this extension, and the player
 * clears that count when no preset has the name, so a Custom chosen before a restart is gone by then. */
#define LIBRARY_PREFS 8
#define PREFS_EQ_NAME 0x8ea
static const char PREFS_PATH[] = "iPod_Control\\Device\\Preferences";

/* The value ID of Apple's About row. Its 'BMap' is Apple's arrow and it has no 'Str ', so a row with it shows the
 * arrow and no value, as Settings' rows that open a list do. The 4G Color's 1.2.1 renumbered it: its Settings menu,
 * Menu 0x278d, gives About 0x25a7 where 3.1.1's gives 0x25ae (ticket 0236); the mini 2G's 1.4.1 keeps 0x25ae
 * (ticket 0230). The Video's 1.3 gives About 0x5ecc in Menu 0x6016 (ticket 0243). */
#if defined(RAINBOS_MODEL_IPOD_4G_COLOR)
#define ARROW_VALUE 0x25a7
#elif defined(RAINBOS_MODEL_IPOD_4G_MONO) || defined(RAINBOS_MODEL_IPOD_MINI_2G)
#define ARROW_VALUE 0x25ae
#elif defined(RAINBOS_MODEL_IPOD_VIDEO_5G) || defined(RAINBOS_MODEL_IPOD_VIDEO_5_5G)
#define ARROW_VALUE 0x5ecc
#else
#error "custom-eq: no values for this model; build it with rainbos-tools' build_ext.py, which names the model"
#endif

#define MAGIC 0x31454352u /* "RCE1" */
static const char PATH[] = "RainbOS\\customeq.set";
static const char LABEL[] = "Custom EQ";
static const u16 NAME[] = {6, 'C', 'u', 's', 't', 'o', 'm'};

static const struct rainbos_api *rb;
/* Each band's gain in steps of STEP_DB, from -STEPS to STEPS. */
static int gain[BANDS];
static u32 table[RECORDS][RECORD_WORDS];
static u32 table_ready;
static u32 library;
/* Preferences named Custom at start-up; cleared once Custom is chosen again. */
static u32 restore_custom;
static u16 preset[PRESET_BYTES / 2];
static char row_text[BANDS][16];

static u32 word(u32 address) { return *(volatile u32 *)address; }

/* The filter number for a band at its gain, or 0 for no stage at 0 dB. */
static u32 filter(u32 band)
{
    int g = gain[band];
    if (!g)
        return 0;
    return APPLE_RECORDS + band * BAND_RECORDS + (u32)(g < 0 ? g + STEPS : g + STEPS - 1);
}

static void load(void)
{
    u32 file[3];
    int fd = apple_open(apple_current_volume(), PATH, OPEN_READ);
    if (fd < 0)
        return;
    if (apple_read(fd, file, sizeof file) == (int)sizeof file && file[0] == MAGIC && file[1] == ~file[2]) {
        u32 valid = 1;
        for (u32 b = 0; b < BANDS; b++)
            valid &= (file[1] >> (4 * b) & 15) <= 2 * STEPS;
        for (u32 b = 0; valid && b < BANDS; b++)
            gain[b] = (int)(file[1] >> (4 * b) & 15) - STEPS;
    }
    apple_close(fd);
}

/* Whether Apple's Preferences file names Custom as the EQ preset. The file layer has no seek, so this reads up to
 * the name in blocks. */
static u32 prefs_name_custom(void)
{
    u16 buf[64];
    u32 at = 0, found = 0, want;
    int fd = apple_open(apple_current_volume(), PREFS_PATH, OPEN_READ);
    if (fd < 0)
        return 0;
    while (at + sizeof buf <= PREFS_EQ_NAME && apple_read(fd, buf, sizeof buf) == (int)sizeof buf)
        at += sizeof buf;
    want = PREFS_EQ_NAME - at + sizeof NAME;
    if (want <= sizeof buf && apple_read(fd, buf, want) == (int)want) {
        const u16 *name = buf + (PREFS_EQ_NAME - at) / 2;
        found = 1;
        for (u32 i = 0; i < sizeof NAME / 2; i++)
            found &= name[i] == NAME[i];
    }
    apple_close(fd);
    return found;
}

/* Returns 1 if the gains reached the file. On external power they stay in memory until a change on battery. */
static int save(void)
{
    u32 packed = 0;
    for (u32 b = 0; b < BANDS; b++)
        packed |= (u32)(gain[b] + STEPS) << (4 * b);
    u32 file[3] = {MAGIC, packed, ~packed};
    if (RAINBOS_EXTERNAL_POWER())
        return 0;
    int fd = apple_open(apple_current_volume(), PATH, OPEN_WRITE);
    if (fd < 0)
        return 0;
    int saved = apple_write(fd, file, sizeof file) == (int)sizeof file;
    apple_close(fd);
    return saved;
}

/* Points Apple's loader at a table of Apple's records followed by the bands', once Apple has chosen the 4G's
 * table at start-up. The address goes first, so the loader never sees the larger count with Apple's table. */
static void install_table(void)
{
    if (table_ready || TABLE_WORD != APPLE_TABLE || COUNT_WORD != APPLE_RECORDS)
        return;
    const u32 *apple = (const u32 *)APPLE_TABLE;
    for (u32 r = 0; r < APPLE_RECORDS; r++)
        for (u32 i = 0; i < RECORD_WORDS; i++)
            table[r][i] = apple[r * RECORD_WORDS + i];
    for (u32 b = 0; b < BANDS; b++)
        for (u32 g = 0; g < BAND_RECORDS; g++)
            for (u32 i = 0; i < RECORD_WORDS; i++)
                table[APPLE_RECORDS + b * BAND_RECORDS + g][i] = (u32)band_records[b][g][i];
    TABLE_WORD = (u32)table;
    COUNT_WORD = RECORDS;
    table_ready = 1;
    rb->log("custom-eq: band records after Apple's 55");
}

static void set_values(u16 *values)
{
    for (u32 i = 0; i < 10; i++)
        values[i] = (u16)(i < BANDS ? filter(i) * VALUE_SCALE : 0);
}

/* Apple's preset step has run: add Custom to the list it made, or bring its values up to date. Custom goes in even
 * before the table is ready: the first library load makes the player right after this step, and the player clears
 * an EQ choice from Preferences that names no preset, so a Custom chosen before a restart needs its node by then.
 * Until the table is installed, Apple's loader skips Custom's filter numbers. */
void on_eq_presets_made(u32 *r)
{
    u32 node;
    install_table();
    library = r[4];
    node = apple_eq_preset_find(library, NAME);
    if (!node) {
        for (u32 i = 0; i < PRESET_BYTES / 2; i++)
            preset[i] = 0;
        for (u32 i = 0; i < sizeof NAME / 2; i++)
            preset[PRESET_NAME / 2 + i] = NAME[i];
        set_values(preset + PRESET_VALUES / 2);
        node = apple_eq_preset_add(library, preset);
        if (!node) {
            rb->log("custom-eq: no memory for the Custom preset");
            return;
        }
    }
    set_values((u16 *)(node + NODE_VALUES));
    set_values((u16 *)(node + NODE_PRESET + PRESET_VALUES));
    /* Put the choice back where the player cleared it, in the mirror, then choose Custom as Settings > EQ does. */
    if (restore_custom && word(library + LIBRARY_PLAYER)) {
        u16 *mirror = (u16 *)(library + LIBRARY_PREFS + PREFS_EQ_NAME);
        restore_custom = 0;
        if (!mirror[0]) {
            for (u32 i = 0; i < sizeof NAME / 2; i++)
                mirror[i] = NAME[i];
            apple_eq_preset_choose(library, NAME, 0);
            rb->log("custom-eq: Custom chosen again, as Preferences name it");
        }
    }
}

/* After a change: Custom's values, and if Custom is the preset Apple is applying, apply it again. */
static void apply(void)
{
    u32 node, player;
    if (!library || !table_ready || !(node = apple_eq_preset_find(library, NAME)))
        return;
    set_values((u16 *)(node + NODE_VALUES));
    set_values((u16 *)(node + NODE_PRESET + PRESET_VALUES));
    player = word(library + LIBRARY_PLAYER);
    if (player && apple_eq_preset_find(library, (const u16 *)(player + PLAYER_PRESET_NAME)) == node)
        apple_eq_preset_choose(library, NAME, 0);
}

/* "60 Hz  +6 dB". */
static void format_row(u32 band)
{
    const char *p = band_names[band];
    char *q = row_text[band];
    int db = gain[band] * STEP_DB;
    while (*p)
        *q++ = *p++;
    *q++ = ' ';
    *q++ = ' ';
    if (db) {
        *q++ = db < 0 ? '-' : '+';
        if (db < 0)
            db = -db;
    }
    if (db >= 10)
        *q++ = '1', db -= 10;
    *q++ = (char)('0' + db);
    *q++ = ' ';
    *q++ = 'd';
    *q++ = 'B';
    *q = 0;
}

static const char *band_text(unsigned band)
{
    return row_text[band];
}

/* Select on a band: the next gain up, from +12 dB round to -12 dB. */
static void choose_band(unsigned band)
{
    gain[band] = gain[band] == STEPS ? -STEPS : gain[band] + 1;
    format_row(band);
    rb->redraw_row(band);
    apply();
    if (!save())
        rb->log("custom-eq: a band changed, not saved");
}

static struct rainbos_list band_list = {0, BANDS, band_text, choose_band, 0};

/* The Settings item: open the band list. */
static int open_list(u32 receiver, u32 nargs, u32 *argv, u32 *result)
{
    (void)receiver, (void)nargs, (void)argv, (void)result;
    for (u32 b = 0; b < BANDS; b++)
        format_row(b);
    rb->open_list(&band_list);
    return 1;
}

void rainbos_init(const struct rainbos_api *api)
{
    unsigned open_id;
    rb = api;
    load();
    restore_custom = prefs_name_custom();
    install_table();
    open_id = api->register_function(open_list);
    band_list.title = api->register_string(LABEL);
    if (!open_id || !band_list.title) {
        api->log("custom-eq: the core's tables are full");
        return;
    }
    if (!api->add_setting(RAINBOS_SETTING_EQ, RAINBOS_TAG_ID(open_id), band_list.title, ARROW_VALUE))
        api->log("custom-eq: Custom EQ after EQ");
}
