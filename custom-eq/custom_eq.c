/* Custom EQ: a Custom preset in Settings > EQ whose five bands a person sets on a Custom EQ list in Settings.
 * Ticket 0073 in the installer repository; the design is in README.md.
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
extern int apple_find_global(u32 scope, u32 tagged_id, u32 *slot);
extern int apple_call(u32 scope, u32 function, u32 nargs, u32 *argv, u32 *result);
extern void apple_store_ref(u32 *slot, u32 value);
extern void apple_title_save(u32 controller, u32 element);
extern void apple_title(u32 controller, u32 element, u32 string_id, u32 provider);
extern void apple_on_key(u32 controller, u32 group, u32 code, u32 handler);
extern void apple_on_enter(u32 controller, u32 handler);
extern void apple_on_return(u32 controller, u32 handler);
extern void apple_clear_key(u32 controller, u32 group, u32 code);
extern void apple_list_header(u32 list, u32 view);
extern u32 apple_list_row(u32 list);
extern u32 apple_view_find(u32 view, u32 kind);
extern void apple_list_select(u32 list_view, u32 row);
extern u32 apple_eq_preset_add(u32 library, const u16 *preset);
extern u32 apple_eq_preset_find(u32 library, const u16 *name);
extern int apple_eq_preset_choose(u32 library, const u16 *name, u32 zero);

#define OPEN_READ 1
#define OPEN_WRITE 2
/* GPIO C2 is low on FireWire power and D3 high on USB power; the core writes nothing then, and nor does this. */
#define GPIOC_INPUT (*(volatile u32 *)0x6000d038)
#define GPIOD_INPUT (*(volatile u32 *)0x6000d03c)

/* Apple's 4G filter table, its count and the RAM word the loader reads the table's address from. */
#define APPLE_TABLE 0x10392e74u
#define APPLE_RECORDS 55
#define TABLE_WORD (*(volatile u32 *)0x1041b5b8)
#define COUNT_WORD (*(volatile u32 *)0x103925d8)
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

#define NIL 0x80000001u
#define SCOPE (*(volatile u32 *)0x1041bab4)
#define NATIVE_OBJECT 0x2c
#define FUNCTION_CODE 0x34
#define TAG_INT(n) ((((u32)(n)) << 1) | 1)

/* Apple's script globals and functions the list uses, as Album Artists uses them: the screen controller, the list,
 * the browse object that answers the list screen's rows, the default keys, the push and the back handler. */
#define G_CONTROLLER 0x99d
#define G_LIST 0x99e
#define G_BROWSE 0x9ad
#define F_DEFAULT_KEYS 0x79e
#define F_PUSH 0x74a
#define F_BACK 0x744
#define TITLE_ELEMENT 0x261f
#define TITLE_PROVIDER 0x80
#define HEADER_VIEW 0x261d
#define LIST_SCREEN 0x2610
#define GROUP_3 3
#define KEY_MENU 0x6e
#define KEY_CLICK 0x6f
#define KEY_3_10 0x10
/* The list's screen view, and the kind of the list view in it. */
#define LIST_SCREEN_VIEW 0x24
#define LIST_VIEW_KIND 0x1700

/* The browse object: its vtable, the row text method's word, and the row count the list reads. Vtable words hold
 * offsets from the vtable. */
#define BROWSE_VTABLE 0x26294u
#define BROWSE_ROWS_WORD 0x262fcu
#define BROWSE_ROWS_STOCK 0x48ffcu
#define BROWSE_COUNT 0x150c
#define BROWSE_CHANGED 0x48
#define TYPE_STR 0x53747220u  /* 'Str ' */
#define TYPE_VMAX 0x564d6178u /* 'VMax' */
#define ROW_TEXT 0x336c
#define COUNT_ID 0x3304

#define MAGIC 0x31454352u /* "RCE1" */
static const char PATH[] = "RainbOS\\customeq.set";
static const char LABEL[] = "Custom EQ";
static const u16 NAME[] = {6, 'C', 'u', 's', 't', 'o', 'm'};

typedef int (*rows_method)(u32 self, u32 type, u32 id, u32 index, u32 *out);

static const struct rainbos_api *rb;
/* Each band's gain in steps of STEP_DB, from -STEPS to STEPS. */
static int gain[BANDS];
static u32 table[RECORDS][RECORD_WORDS];
static u32 table_ready;
static u32 library;
static u16 preset[PRESET_BYTES / 2];
static unsigned label_id, enter_id, choose_id, back_id;
static u32 mode;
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

/* Returns 1 if the gains reached the file. On external power they stay in memory until a change on battery. */
static int save(void)
{
    u32 packed = 0;
    for (u32 b = 0; b < BANDS; b++)
        packed |= (u32)(gain[b] + STEPS) << (4 * b);
    u32 file[3] = {MAGIC, packed, ~packed};
    if (!(GPIOC_INPUT & 0x04) || (GPIOD_INPUT & 0x08))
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

/* Apple's preset step has run: add Custom to the list it made, or bring its values up to date. */
void on_eq_presets_made(u32 *r)
{
    u32 node;
    install_table();
    library = r[4];
    if (!table_ready)
        return;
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

static u32 global(u32 id)
{
    u32 slot = NIL;
    apple_find_global(SCOPE, RAINBOS_TAG_ID(id), &slot);
    return slot;
}

/* The C object of a native global. The lookup adds a reference, which this releases; the global keeps the object. */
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

/* Tells the list that the browse object's row count has changed, so that it asks again. */
static void count_changed(u32 browse)
{
    u32 vtable = word(browse);
    ((void (*)(u32, u32, u32))(vtable + word(vtable + BROWSE_CHANGED)))(browse, TYPE_VMAX, COUNT_ID);
}

/* The browse object's row text method, in place of Apple's: the bands while the list is open. */
static int rows(u32 self, u32 type, u32 id, u32 index, u32 *out)
{
    if (mode && type == TYPE_STR && id == ROW_TEXT) {
        *out = (u32)(index < BANDS ? row_text[index] : "");
        return 1;
    }
    return ((rows_method)(BROWSE_VTABLE + BROWSE_ROWS_STOCK))(self, type, id, index, out);
}

/* The Settings item: open the band list on Apple's list screen, as Artists opens. */
static int open_list(u32 receiver, u32 nargs, u32 *argv, u32 *result)
{
    u32 controller = native(G_CONTROLLER), browse = native(G_BROWSE);
    (void)receiver, (void)nargs, (void)argv, (void)result;
    if (!controller || !browse)
        return 1;
    for (u32 b = 0; b < BANDS; b++)
        format_row(b);
    mode = 1;
    apple_title_save(controller, TITLE_ELEMENT);
    apple_title(controller, TITLE_ELEMENT, label_id, TITLE_PROVIDER);
    apple_clear_key(controller, GROUP_3, KEY_3_10);
    *(volatile u32 *)(browse + BROWSE_COUNT) = BANDS;
    count_changed(browse);
    apple_on_enter(controller, RAINBOS_TAG_ID(enter_id));
    apple_on_return(controller, RAINBOS_TAG_ID(F_DEFAULT_KEYS));
    return 1;
}

static int enter_list(u32 receiver, u32 nargs, u32 *argv, u32 *result)
{
    u32 controller = native(G_CONTROLLER), list = native(G_LIST), screen = TAG_INT(LIST_SCREEN);
    (void)receiver, (void)nargs, (void)argv, (void)result;
    if (!controller || !list)
        return 1;
    apple_on_key(controller, GROUP_3, KEY_MENU, RAINBOS_TAG_ID(back_id));
    apple_on_key(controller, GROUP_3, KEY_CLICK, RAINBOS_TAG_ID(choose_id));
    apple_list_header(list, HEADER_VIEW);
    call(F_PUSH, 1, &screen);
    return 1;
}

/* Select on a band: the next gain up, from +12 dB round to -12 dB. */
static int choose_band(u32 receiver, u32 nargs, u32 *argv, u32 *result)
{
    u32 list = native(G_LIST), band, view;
    (void)receiver, (void)nargs, (void)argv, (void)result;
    if (!list || (band = apple_list_row(list)) >= BANDS)
        return 1;
    gain[band] = gain[band] == STEPS ? -STEPS : gain[band] + 1;
    format_row(band);
    /* Highlighting the row again redraws it with its new text. */
    if ((view = apple_view_find(word(list + LIST_SCREEN_VIEW), LIST_VIEW_KIND)))
        apple_list_select(view, band);
    apply();
    if (!save())
        rb->log("custom-eq: a band changed, not saved");
    return 1;
}

static int leave_list(u32 receiver, u32 nargs, u32 *argv, u32 *result)
{
    (void)receiver, (void)result;
    mode = 0;
    call(F_BACK, nargs, argv);
    return 1;
}

/* An Artists list is opening, so the band list has gone, by Menu or any other way out. */
void on_artists_recount(u32 *r)
{
    (void)r;
    mode = 0;
}

static unsigned no_value(void)
{
    return 0;
}

void rainbos_init(const struct rainbos_api *api)
{
    unsigned open_id, value_id;
    rb = api;
    load();
    install_table();
    open_id = api->register_function(open_list);
    enter_id = api->register_function(enter_list);
    choose_id = api->register_function(choose_band);
    back_id = api->register_function(leave_list);
    label_id = api->register_string(LABEL);
    value_id = api->register_value(no_value);
    if (!open_id || !enter_id || !choose_id || !back_id || !label_id || !value_id) {
        api->log("custom-eq: the core's tables are full");
        return;
    }
    if (api->patch_word(BROWSE_ROWS_WORD, BROWSE_ROWS_STOCK, (u32)rows - BROWSE_VTABLE))
        return;
    if (!api->add_setting(RAINBOS_SETTING_EQ, RAINBOS_TAG_ID(open_id), label_id, value_id))
        api->log("custom-eq: Custom EQ after EQ");
}
