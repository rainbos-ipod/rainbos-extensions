/* Album Artists on the iPod Video's RetailOS 1.3 (ticket 0260): album_artists.c's design on 1.3's library code, which
 * is 3.1.1's with the fields moved; album_artists.c builds for every other model and this file for the Video. The
 * addresses are in rainbos-video's sdk/apple.ld.
 *
 * The importer's skip path stores each track's album artist, and its sort form (kind 29), in the artists' string pool,
 * and this keeps the pool indices per record. Choosing Album Artists builds a sorted table of the distinct album
 * artists, shaped like Apple's Artists table, and opens Apple's Artists screen in a mode. While the mode is on, the
 * hooks answer Apple's reads of the Artists table from this table, and the browse test that keeps the chosen artist's
 * tracks reads each track's album artist. Menu on the list leaves the mode. A track with no album artist counts
 * under its artist.
 *
 * 1.3's pool gives a track its own index even where another track holds the same text, so the table is built from the
 * names' text, not their indices. */

#if defined(RAINBOS_MODEL_IPOD_VIDEO_5G) || defined(RAINBOS_MODEL_IPOD_VIDEO_5_5G)

#include "rainbos.h"

typedef rainbos_u32 u32;
typedef unsigned short u16;

extern int apple_find_global(u32 scope, u32 tagged_id, u32 *slot);
extern int apple_call(u32 scope, u32 function, u32 nargs, u32 *argv, u32 *result);
extern void apple_store_ref(u32 *slot, u32 value);
extern void apple_title_save(u32 controller, u32 element);
extern void apple_title(u32 controller, u32 element, u32 string_id, u32 provider);
extern void apple_clear_key(u32 controller, u32 group, u32 code);
extern void apple_on_return(u32 controller, u32 handler);
extern void apple_browse_reset(u32 browse);
extern void apple_artists_count(u32 browse);
extern void apple_on_key(u32 controller, u32 group, u32 code, u32 handler);
extern void apple_on_enter(u32 controller, u32 handler);
extern int apple_read_string_element(u32 reader, u32 one, u32 kind, u32 pool, u32 *slot, u32 one_more);
extern void apple_pool_text(u32 pool, u32 index, u16 *buf);
extern void apple_hold_pools(u32 db);
extern void apple_release_pools(u32 db);
extern u32 apple_browse_main(u32 browser);
extern u32 apple_browse_list(u32 browser);
extern u32 apple_browse_node(u32 list, u32 order, u32 zero, u32 i);
extern int apple_browse_keep(u32 browser, u32 entry, u32 zero);
extern void apple_record_artist(u32 record, u32 *text, u32 *units);

#define NIL 0x80000001u
#define SCOPE (*(volatile u32 *)APPLE_LD(apple_script_scope))
#define NATIVE_OBJECT 0x2c
#define FUNCTION_CODE 0x34

#define KIND_ALBUM_ARTIST 22
#define KIND_SORT_ALBUM_ARTIST 29

#define G_CONTROLLER APPLE_LD(apple_global_controller)
#define G_BROWSE APPLE_LD(apple_global_browse)
#define F_ARTISTS APPLE_LD(apple_function_artists)
#define F_ARTISTS_ENTER APPLE_LD(apple_function_artists_enter)
#define F_BACK APPLE_LD(apple_function_back)
#define F_DEFAULT_KEYS APPLE_LD(apple_function_default_keys)
#define MUSIC_MENU_ID APPLE_LD(apple_menu_music)
#define TITLE_ELEMENT APPLE_LD(apple_view_title)
#define TITLE_PROVIDER 0x80
#define GROUP_3 3
#define KEY_MENU 0x6e
#define KEY_3_10 0x10

/* The browse object's browser; the main browser's database; the browser's Artists table and its letters and count;
 * a database's artists' pool; a record's artist; an entry's record. */
#define BROWSE_BROWSER 0x1c
#define MAIN_DB 0xcf8
#define BROWSER_TABLE 0xc48
#define BROWSER_LETTERS 0xc4c
#define BROWSER_TABLE_LEN 0xc50
#define DB_ARTIST_POOL 0xe0
#define RECORD_ARTIST 0x2c
#define ENTRY_RECORD 0x20
/* A list's node count is the sum of two halfwords in its root, as Apple's table builder 0xd080c reads it. */
#define LIST_ROOT 0x28
#define ROOT_NODES 0x30
#define ROOT_MORE_NODES 0x32
#define ORDER_ARTIST 7

/* The import stack at the skip site, and the registers there: the record in r4, the database in r6, the reader in
 * sb. */
#define SP_HEADER_LEN 0x410
#define SP_LEN 0x414
#define SP_KIND 0x418

/* The controller's level records: its navigation object, the current level, the level under. */
#define CONTROLLER_NAV 0xe0
#define NAV_LEVEL 4
#define LEVEL_UNDER 0x10
#define LEVEL_WALK 32

#define FIRST_CAPACITY 1024
#define KEY_UNITS 32
#define TEXT_UNITS 256

static const struct rainbos_api *rb;
static const char LABEL[] = "Album Artists";

/* What the importer kept for one record: pool indices, 0 for none. Sorted by record. */
struct entry {
    u32 record;
    u32 album_artist;
    u32 sort;
};
static struct entry *map;
static u32 map_len, map_cap;

/* The table of distinct album artists in order, as pool indices, and the browser it was built for. */
static u32 *table;
static u32 table_len;
static u32 table_browser;

/* The mode: the browser it is for, and the level Album Artists' screen entered, 0 until it has. */
static u32 mode;
static u32 mode_browser;
static u32 mode_level;
static u32 controller_object;
/* Stands in for the browser in Apple's reads of the Artists table while the mode is on: the words Apple reads at
 * BROWSER_TABLE, BROWSER_LETTERS and BROWSER_TABLE_LEN. */
static u32 stand_in[(BROWSER_TABLE_LEN - BROWSER_TABLE) / 4 + 1];
#define STAND_IN ((u32)stand_in - BROWSER_TABLE)
#define STAND_IN_WORD(field) stand_in[((field) - BROWSER_TABLE) / 4]

static unsigned open_id, enter_id, back_id, label_id;

static u32 word(u32 address) { return *(volatile u32 *)address; }

static void log_count(const char *before, u32 n, const char *after)
{
    char line[96], digits[11];
    u32 at = 0, d = 0;
    while (*before && at < 40)
        line[at++] = *before++;
    do {
        u32 q = 0, r = n;
        while (r >= 10) { r -= 10; q++; }
        digits[d++] = (char)('0' + r);
        n = q;
    } while (n);
    while (d)
        line[at++] = digits[--d];
    while (*after && at < sizeof line - 1)
        line[at++] = *after++;
    line[at] = 0;
    rb->log(line);
}

static struct entry *find(u32 record)
{
    u32 lo = 0, hi = map_len;
    while (lo < hi) {
        u32 mid = (lo + hi) >> 1;
        if (map[mid].record < record)
            lo = mid + 1;
        else
            hi = mid;
    }
    return lo < map_len && map[lo].record == record ? &map[lo] : 0;
}

/* The entry for a record, made if there is none. Records arrive in ascending order on the import, so this
 * appends; one that arrives out of order is inserted. 0 if memory runs out. */
static struct entry *entry_for(u32 record)
{
    struct entry *e;
    u32 at;
    if (map_len && map[map_len - 1].record == record)
        return &map[map_len - 1];
    if (map_len && record < map[map_len - 1].record && (e = find(record)))
        return e;
    if (map_len == map_cap) {
        u32 cap = map_cap ? map_cap * 2 : FIRST_CAPACITY;
        struct entry *grown = rb->alloc(cap * sizeof *grown);
        if (!grown)
            return 0;
        for (u32 i = 0; i < map_len; i++)
            grown[i] = map[i];
        if (map)
            rb->free(map);
        map = grown;
        map_cap = cap;
    }
    at = map_len;
    while (at && map[at - 1].record > record) {
        map[at] = map[at - 1];
        at--;
    }
    map[at].record = record;
    map[at].album_artist = 0;
    map[at].sort = 0;
    map_len++;
    return &map[at];
}

static void forget_library(void)
{
    if (map)
        rb->free(map);
    if (table)
        rb->free(table);
    map = 0;
    map_len = map_cap = 0;
    table = 0;
    table_len = 0;
    table_browser = 0;
    mode = 0;
}

/* The database load starts on every import, after a sync too, and the pool indices kept from the last one mean
 * nothing to the new database. */
void on_parse_start(u32 *r)
{
    (void)r;
    forget_library();
}

/* Apple skips kinds 22 and 29. Read them into the artists' pool instead, as Apple reads kind 4, and skip nothing.
 * If the read fails, Apple's skip runs as it would have. */
void on_import_skip(u32 *r)
{
    u32 sp = RAINBOS_SP(r);
    u32 kind = word(sp + SP_KIND);
    struct entry *e;
    if (kind != KIND_ALBUM_ARTIST && kind != KIND_SORT_ALBUM_ARTIST)
        return;
    e = entry_for(r[4]);
    if (!e)
        return;
    if (apple_read_string_element(r[9], 1, kind, r[6] + DB_ARTIST_POOL,
                                  kind == KIND_ALBUM_ARTIST ? &e->album_artist : &e->sort, 1) == 0)
        *(volatile u32 *)(sp + SP_LEN) = word(sp + SP_HEADER_LEN);
}

static u16 fold(u16 c)
{
    if ((c >= 'a' && c <= 'z') || (c >= 0xe0 && c <= 0xfe && c != 0xf7))
        return (u16)(c - 0x20);
    return c;
}

static int is_the(const u16 *text)
{
    return text[0] > 4 && fold(text[1]) == 'T' && fold(text[2]) == 'H' && fold(text[3]) == 'E' && text[4] == ' ';
}

static int compare_keys(const u16 *a, const u16 *b)
{
    for (u32 i = 0; i < KEY_UNITS; i++) {
        if (a[i] != b[i])
            return a[i] < b[i] ? -1 : 1;
        if (!a[i])
            break;
    }
    return 0;
}

/* Heapsort, so that sorting needs no memory and no division. less(i, j) compares items i and j; swap exchanges
 * them. */
struct sorter {
    int (*less)(const struct sorter *, u32, u32);
    void (*swap)(const struct sorter *, u32, u32);
    u32 *words;
    u16 *keys;
};

static void sift(const struct sorter *s, u32 root, u32 end)
{
    for (;;) {
        u32 child = 2 * root + 1;
        if (child >= end)
            return;
        if (child + 1 < end && s->less(s, child, child + 1))
            child++;
        if (!s->less(s, root, child))
            return;
        s->swap(s, root, child);
        root = child;
    }
}

static void heapsort(const struct sorter *s, u32 n)
{
    for (u32 i = n >> 1; i-- > 0;)
        sift(s, i, n);
    for (u32 end = n; end-- > 1;) {
        s->swap(s, 0, end);
        sift(s, 0, end);
    }
}

/* Triples of words, {hash of the name, name, sort}, by hash. */
static int triple_less(const struct sorter *s, u32 i, u32 j) { return s->words[3 * i] < s->words[3 * j]; }

static void triple_swap(const struct sorter *s, u32 i, u32 j)
{
    for (u32 k = 0; k < 3; k++) {
        u32 a = s->words[3 * i + k];
        s->words[3 * i + k] = s->words[3 * j + k];
        s->words[3 * j + k] = a;
    }
}

/* Indices into the keys, by key. */
static int key_less(const struct sorter *s, u32 i, u32 j)
{
    return compare_keys(s->keys + s->words[i] * KEY_UNITS, s->keys + s->words[j] * KEY_UNITS) < 0;
}

static void index_swap(const struct sorter *s, u32 i, u32 j)
{
    u32 a = s->words[i];
    s->words[i] = s->words[j];
    s->words[j] = a;
}

/* FNV-1a over a counted text's units. */
static u32 hash(const u16 *text)
{
    u32 h = 0x811c9dc5u;
    for (u32 i = 1; i <= text[0]; i++)
        h = (h ^ text[i]) * 0x01000193u;
    return h;
}

static int same_text(const u16 *a, const u16 *b)
{
    for (u32 i = 0; i <= a[0]; i++)
        if (a[i] != b[i])
            return 0;
    return 1;
}

enum build { BUILT, NO_LIST, NO_MEMORY };

/* Builds the table for the list the browse screens show from the Music menu: every track Apple's own Artists
 * builder walks and keeps, under its album artist or else its artist, once per distinct name, sorted by the sort
 * album artist where a track has one and otherwise by the name without a leading "The ". */
static enum build build_table(u32 browser)
{
    u32 main = apple_browse_main(browser), db = main ? word(main + MAIN_DB) : 0, pool = db + DB_ARTIST_POOL;
    u32 list = apple_browse_list(browser), root, nodes, n = 0, distinct = 0;
    u32 *triples, *order = 0, *built = 0;
    u16 *keys = 0, text[TEXT_UNITS], other[TEXT_UNITS];
    struct sorter s;
    if (!list || !db || !(root = word(list + LIST_ROOT)))
        return NO_LIST;
    nodes = *(volatile u16 *)(root + ROOT_NODES) + *(volatile u16 *)(root + ROOT_MORE_NODES);
    triples = rb->alloc((nodes ? nodes : 1) * 12);
    if (!triples)
        return NO_MEMORY;

    apple_hold_pools(db);
    for (u32 i = 0; i < nodes; i++) {
        u32 node = apple_browse_node(list, ORDER_ARTIST, 0, i), record, name, sort = 0;
        struct entry *e;
        if (!node || !apple_browse_keep(browser, node, 0))
            continue;
        record = word(node + ENTRY_RECORD);
        e = find(record);
        name = e && e->album_artist ? e->album_artist : word(record + RECORD_ARTIST);
        if (e && e->album_artist)
            sort = e->sort;
        if (!name)
            continue;
        apple_pool_text(pool, name, text);
        if (!text[0])
            continue;
        triples[3 * n] = hash(text);
        triples[3 * n + 1] = name;
        triples[3 * n + 2] = sort;
        n++;
    }

    /* One triple per distinct text: among triples of one hash, each is compared with those kept before it. */
    s.less = triple_less;
    s.swap = triple_swap;
    s.words = triples;
    heapsort(&s, n);
    for (u32 i = 0, group = 0; i < n; i++) {
        u32 k, dup = 0;
        if (!distinct || triples[3 * (distinct - 1)] != triples[3 * i]) {
            group = distinct;
        } else {
            apple_pool_text(pool, triples[3 * i + 1], text);
            for (k = group; k < distinct && !dup; k++) {
                apple_pool_text(pool, triples[3 * k + 1], other);
                if (same_text(text, other)) {
                    dup = 1;
                    if (!triples[3 * k + 2])
                        triples[3 * k + 2] = triples[3 * i + 2];
                }
            }
        }
        if (dup)
            continue;
        triples[3 * distinct] = triples[3 * i];
        triples[3 * distinct + 1] = triples[3 * i + 1];
        triples[3 * distinct + 2] = triples[3 * i + 2];
        distinct++;
    }

    keys = rb->alloc((distinct ? distinct : 1) * KEY_UNITS * sizeof *keys);
    order = rb->alloc((distinct ? distinct : 1) * 4);
    built = rb->alloc((distinct ? distinct : 1) * 4);
    if (keys && order && built) {
        for (u32 i = 0; i < distinct; i++) {
            u32 sort = triples[3 * i + 2], from = 1, k = 0;
            u16 *key = keys + i * KEY_UNITS;
            apple_pool_text(pool, sort ? sort : triples[3 * i + 1], text);
            if (!sort && is_the(text))
                from = 5;
            while (from <= text[0] && k < KEY_UNITS - 1)
                key[k++] = fold(text[from++]);
            while (k < KEY_UNITS)
                key[k++] = 0;
            order[i] = i;
        }
        s.less = key_less;
        s.swap = index_swap;
        s.words = order;
        s.keys = keys;
        heapsort(&s, distinct);
        for (u32 i = 0; i < distinct; i++)
            built[i] = triples[3 * order[i] + 1];
    }
    apple_release_pools(db);

    rb->free(triples);
    if (keys)
        rb->free(keys);
    if (order)
        rb->free(order);
    if (!keys || !order || !built) {
        if (built)
            rb->free(built);
        return NO_MEMORY;
    }
    if (table)
        rb->free(table);
    table = built;
    table_len = distinct;
    table_browser = browser;
    log_count("album-artists: ", distinct, " album artists");
    return BUILT;
}

static u32 global(u32 id)
{
    u32 slot = NIL;
    apple_find_global(SCOPE, RAINBOS_TAG_ID(id), &slot);
    return slot;
}

/* The C object of a native global, such as the screen controller. The lookup adds a reference, which this
 * releases; the global keeps the object. */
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

static u32 current_level(void)
{
    u32 nav = controller_object ? word(controller_object + CONTROLLER_NAV) : 0;
    return nav ? word(nav + NAV_LEVEL) : 0;
}

/* Whether Album Artists' level is still on the screen stack: its own screen or one entered from it. Menu leaves the
 * mode; this also ends it when another way out, such as Now Playing's, has dropped the level. */
static int level_live(void)
{
    u32 r = current_level(), n;
    if (!mode_level)
        return 1;
    for (n = 0; r && n < LEVEL_WALK; n++, r = word(r + LEVEL_UNDER))
        if (r == mode_level)
            return 1;
    return 0;
}

/* The Album Artists item: what Artists' 4200 and 4201 do, with this title and this on-enter handler, and without
 * 4200's step that opens the songs at once when the list holds one artist. It can't call 4200 and then change the
 * handler, because each on-enter handler set is a level of the screen stack, and Menu would fall back from this one
 * into Artists'. If the table can't be built, Artists opens instead. */
static int open_album_artists(u32 receiver, u32 nargs, u32 *argv, u32 *result)
{
    u32 browse = native(G_BROWSE), controller = native(G_CONTROLLER), browser;
    enum build built = BUILT;
    (void)receiver, (void)nargs, (void)argv, (void)result;
    if (!browse || !controller || !(browser = word(browse + BROWSE_BROWSER)))
        return 1;
    controller_object = controller;
    apple_browse_reset(browse);
    if (!table || table_browser != browser)
        built = build_table(browser);
    if (built != BUILT) {
        rb->log(built == NO_LIST ? "album-artists: no browse list to read the album artists from; opening Artists"
                                 : "album-artists: not enough memory for the table; opening Artists");
        mode = 0;
        call(F_ARTISTS, 0, 0);
        return 1;
    }
    STAND_IN_WORD(BROWSER_TABLE) = (u32)table;
    STAND_IN_WORD(BROWSER_LETTERS) = 0;
    STAND_IN_WORD(BROWSER_TABLE_LEN) = table_len;
    mode_browser = browser;
    mode_level = 0;
    mode = 1;
    apple_title_save(controller, TITLE_ELEMENT);
    apple_title(controller, TITLE_ELEMENT, label_id, TITLE_PROVIDER);
    apple_clear_key(controller, GROUP_3, KEY_3_10);
    apple_artists_count(browse);
    apple_on_enter(controller, RAINBOS_TAG_ID(enter_id));
    apple_on_return(controller, RAINBOS_TAG_ID(F_DEFAULT_KEYS));
    return 1;
}

/* Artists' on-enter handler, then Menu bound to this extension's back handler. Apple runs it again when Menu comes
 * back to the level. */
static int enter_album_artists(u32 receiver, u32 nargs, u32 *argv, u32 *result)
{
    u32 controller = native(G_CONTROLLER);
    (void)receiver, (void)result;
    if (!controller)
        return 1;
    controller_object = controller;
    call(F_ARTISTS_ENTER, nargs, argv);
    if (mode && !mode_level)
        mode_level = current_level();
    apple_on_key(controller, GROUP_3, KEY_MENU, RAINBOS_TAG_ID(back_id));
    return 1;
}

/* Menu on the list: leave the mode, then go back as Artists does. */
static int leave_album_artists(u32 receiver, u32 nargs, u32 *argv, u32 *result)
{
    (void)receiver, (void)result;
    mode = 0;
    call(F_BACK, nargs, argv);
    return 1;
}

static int in_mode(u32 browser)
{
    if (!mode || browser != mode_browser)
        return 0;
    if (!level_live()) {
        mode = 0;
        return 0;
    }
    return 1;
}

void on_artist_row_name(u32 *r)
{
    if (in_mode(r[4]))
        r[4] = STAND_IN;
}

void on_artist_count(u32 *r)
{
    if (in_mode(r[4]))
        r[4] = STAND_IN;
}

void on_artist_choose(u32 *r)
{
    if (in_mode(r[4]))
        r[0] = table_len;
}

/* The browse keep test has just read the track's artist to compare with the chosen one. While the mode is on, hand
 * it the track's album artist instead, read the same way from a record that holds only the database and the album
 * artist's index. r5 is the browser and r4 the entry. */
void on_keep_artist(u32 *r)
{
    u32 sp = RAINBOS_SP(r), record, fake[RECORD_ARTIST / 4 + 1];
    struct entry *e;
    if (!in_mode(r[5]))
        return;
    record = word(r[4] + ENTRY_RECORD);
    e = find(record);
    if (!e || !e->album_artist)
        return;
    fake[0] = word(record);
    fake[RECORD_ARTIST / 4] = e->album_artist;
    apple_record_artist((u32)fake, (u32 *)(sp + 8), (u32 *)(sp + 4));
}

void rainbos_init(const struct rainbos_api *api)
{
    rb = api;
    if (api->minor < 4) {
        api->log("album-artists: needs API 1.4");
        return;
    }
    open_id = api->register_function(open_album_artists);
    enter_id = api->register_function(enter_album_artists);
    back_id = api->register_function(leave_album_artists);
    if (!open_id || !enter_id || !back_id) {
        api->log("album-artists: the core's function table is full");
        return;
    }
    label_id = api->register_string(LABEL);
    if (!label_id) {
        api->log("album-artists: the core's string table is full");
        return;
    }
    if (!api->add_menu_item(MUSIC_MENU_ID, RAINBOS_TAG_ID(F_ARTISTS), RAINBOS_TAG_ID(open_id), label_id))
        api->log("album-artists: Music has Album Artists after Artists");
}

#elif !defined(RAINBOS_MODEL_IPOD_4G_MONO) && !defined(RAINBOS_MODEL_IPOD_MINI_2G) && !defined(RAINBOS_MODEL_IPOD_4G_COLOR)
#error "album-artists: no source for this model; build it with rainbos-tools' build_ext.py, which names the model"
#endif
