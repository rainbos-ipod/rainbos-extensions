/* Album Artists: a ninth Music item that lists the library by album artist, the tag iTunes writes as mhod kind 22
 * and RetailOS 3.1.1 skips. Ticket 0036.
 *
 * Apple does the browsing. The importer's skip path stores each track's album artist, and its sort form (kind 29),
 * in the artists' string pool, and this keeps the pool indices per record. Choosing Album Artists builds a sorted
 * table of the distinct album artists, shaped like Apple's Artists table, and opens Apple's Artists screen in a
 * mode. While the mode is on, the hooks answer Apple's reads of the Artists table from this table, and the browse
 * filter that keeps the chosen artist's tracks reads each track's album artist. Menu on the list leaves the mode. A track
 * with no album artist counts under its artist. */

#if defined(RAINBOS_MODEL_IPOD_4G_MONO) || defined(RAINBOS_MODEL_IPOD_MINI_2G) || defined(RAINBOS_MODEL_IPOD_4G_COLOR)

#include "rainbos.h"

typedef rainbos_u32 u32;
typedef unsigned short u16;

extern int apple_find_global(u32 scope, u32 tagged_id, u32 *slot);
extern int apple_call(u32 scope, u32 function, u32 nargs, u32 *argv, u32 *result);
extern void apple_store_ref(u32 *slot, u32 value);
extern void apple_title_save(u32 controller, u32 element);
extern void apple_title(u32 controller, u32 element, u32 string_id, u32 provider);
extern void apple_on_key(u32 controller, u32 group, u32 code, u32 handler);
extern void apple_on_enter(u32 controller, u32 handler);
extern void apple_list_header(u32 list, u32 view);
extern void apple_browse_mode(u32 browse, u32 one);
extern void apple_artists_count(u32 browse);
extern void apple_clear_key(u32 controller, u32 group, u32 code);
extern void apple_on_return(u32 controller, u32 handler);
extern int apple_read_string_element(u32 stream, u32 one, u32 kind, u32 pool, u32 *slot);
extern void apple_pool_text(u32 pool, u32 index, u16 *buf);
extern void apple_hold_pools(u32 db);
extern void apple_release_pools(u32 db);
extern u32 apple_browse_list(u32 manager);
extern u32 apple_browse_node(u32 list, u32 order, u32 zero, u32 i);
extern int apple_browse_keep(u32 manager, u32 node);
extern void apple_record_artist(u32 record, u32 *text, u32 *units);

#define NIL 0x80000001u
#define SCOPE (*(volatile u32 *)APPLE_LD(apple_script_scope))
/* A native global's C object, with bit 0 set, and a script function's code, as apple_call takes it. */
#define NATIVE_OBJECT 0x2c
#define FUNCTION_CODE 0x34

#define KIND_ALBUM_ARTIST 22
#define KIND_SORT_ALBUM_ARTIST 29

/* The Music menu, Menu 0x25ee. Album Artists goes after Artists, whose action is F_ARTISTS. */
#define MUSIC_MENU_ID APPLE_LD(apple_menu_music)

/* Apple's script globals and functions this uses: the screen controller, the browse object, Artists' opening
 * function, its on-enter handler and the back handler its Menu key runs. Each model numbers them its own way, so
 * they come from its sdk/apple.ld; the comments give 3.1.1's. */
#define G_CONTROLLER APPLE_LD(apple_global_controller) /* 3.1.1's 0x99d */
#define G_LIST APPLE_LD(apple_global_list)             /* 0x99e */
#define G_BROWSE APPLE_LD(apple_global_browse)         /* 0x9ad */
#define F_ARTISTS APPLE_LD(apple_function_artists)     /* 0x83a */
#define F_DEFAULT_KEYS APPLE_LD(apple_function_default_keys) /* 0x79e */
#define F_PUSH APPLE_LD(apple_function_push)           /* 0x74a */
#define F_BACK APPLE_LD(apple_function_back)           /* 0x744 */
#define TITLE_ELEMENT APPLE_LD(apple_view_title)     /* 0x261f */
#define TITLE_PROVIDER 0x80
#define HEADER_VIEW APPLE_LD(apple_view_list_header) /* 0x261d */
#define LIST_SCREEN APPLE_LD(apple_view_artists)     /* 0x2610 */
/* Artists' keys, each a group and a code, and their handlers. In group 3, Menu and a click on a row; (3, 0x10) and
 * (2, 0x6f) are keys whose inputs ticket 0055 will name. */
#define GROUP_3 3
#define GROUP_2 2
#define KEY_MENU 0x6e
#define KEY_CLICK 0x6f
#define KEY_3_10 0x10
#define KEY_2_6F 0x6f
#define F_CLICK APPLE_LD(apple_function_artists_click) /* 0x83d */
#define F_3_10 APPLE_LD(apple_function_artists_3_10)   /* 0x83f */
#define F_2_6F APPLE_LD(apple_function_artists_2_6f)   /* 0x83e */
#define TAG_INT(n) ((((u32)(n)) << 1) | 1)

/* The browse object's manager, and the manager's fields the Artists table uses: the database, and the table and
 * its count. */
#define BROWSE_MANAGER 0x1c
#define MANAGER_DB 0xa70
#define MANAGER_TABLE 0xa8c
#define MANAGER_TABLE_LEN 0xa90
#define DB_ARTIST_POOL 0xdc
#define RECORD_ARTIST 0x28
#define NODE_RECORD 0x20
/* A browse list's node count is the sum of two halfwords in a block the list points to, as apple_browse_node
 * bounds its index. */
#define LIST_INFO 0x24
#define INFO_NODES 0x2c
#define INFO_MORE_NODES 0x2e
/* The keep test's stack at the artist site: the artist accessor's outputs, the text and its length in units. */
#define SP_KEEP_TEXT 8
#define SP_KEEP_UNITS 4
#define BROWSE_ORDER_ARTIST 7

/* The import stack at the skip site. */
#define SP_HEADER_LEN 0x410
#define SP_LEN 0x414
#define SP_KIND 0x418
#define SP_ARTIST_POOL 0x5c0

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

/* The table of distinct album artists in order, as pool indices, and the manager it was built for. */
static u32 *table;
static u32 table_len;
static u32 table_manager;

static u32 mode;
static u32 mode_manager;
/* Stands in for the manager in Apple's reads of the Artists table while the mode is on: the words Apple reads
 * at MANAGER_DB, MANAGER_TABLE and MANAGER_TABLE_LEN. */
static u32 stand_in[(MANAGER_TABLE_LEN - MANAGER_DB) / 4 + 1];
#define STAND_IN ((u32)stand_in - MANAGER_DB)
#define STAND_IN_WORD(field) stand_in[((field) - MANAGER_DB) / 4]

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
    table_manager = 0;
    mode = 0;
}

/* The parse driver starts on every import, after a sync too, and the pool indices kept from the last one mean
 * nothing to the new database. */
void on_parse_start(u32 *r)
{
    (void)r;
    forget_library();
}

/* Apple seeks past kinds 22 and 29. Read them into the artists' pool instead, as Apple reads kind 4, and seek past
 * nothing. If the read fails, Apple's seek runs as it would have. */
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
    if (apple_read_string_element(r[6], 1, kind, word(sp + SP_ARTIST_POOL),
                                  kind == KIND_ALBUM_ARTIST ? &e->album_artist : &e->sort) == 0)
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

/* Pairs of words, {album artist, sort}, by album artist. */
static int pair_less(const struct sorter *s, u32 i, u32 j) { return s->words[2 * i] < s->words[2 * j]; }

static void pair_swap(const struct sorter *s, u32 i, u32 j)
{
    u32 a = s->words[2 * i], b = s->words[2 * i + 1];
    s->words[2 * i] = s->words[2 * j];
    s->words[2 * i + 1] = s->words[2 * j + 1];
    s->words[2 * j] = a;
    s->words[2 * j + 1] = b;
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

enum build { BUILT, NO_LIST, NO_MEMORY };

/* Builds the table for the list the browse screens show from the Music menu: every track Apple's own Artists
 * builder counts, under its album artist or else its artist, once per distinct name, sorted by the sort album
 * artist where the track has one and otherwise by the name without a leading "The ". */
static enum build build_table(u32 manager)
{
    u32 db = word(manager + MANAGER_DB), pool = db + DB_ARTIST_POOL;
    u32 list = apple_browse_list(manager), info, nodes, n = 0, distinct = 0;
    u32 *pairs, *order = 0, *built = 0;
    u16 *keys = 0, text[TEXT_UNITS];
    struct sorter s;
    if (!list)
        return NO_LIST;
    info = word(list + LIST_INFO);
    nodes = *(volatile u16 *)(info + INFO_NODES) + *(volatile u16 *)(info + INFO_MORE_NODES);
    pairs = rb->alloc((nodes ? nodes : 1) * 8);
    if (!pairs)
        return NO_MEMORY;

    apple_hold_pools(db);
    for (u32 i = 0; i < nodes; i++) {
        u32 node = apple_browse_node(list, BROWSE_ORDER_ARTIST, 0, i), record, name, sort = 0;
        struct entry *e;
        if (!node || !apple_browse_keep(manager, node))
            continue;
        record = word(node + NODE_RECORD);
        e = find(record);
        name = e && e->album_artist ? e->album_artist : word(record + RECORD_ARTIST);
        if (e && e->album_artist)
            sort = e->sort;
        if (!name)
            continue;
        pairs[2 * n] = name;
        pairs[2 * n + 1] = sort;
        n++;
    }

    s.less = pair_less;
    s.swap = pair_swap;
    s.words = pairs;
    heapsort(&s, n);
    for (u32 i = 0; i < n; i++) {
        if (distinct && pairs[2 * (distinct - 1)] == pairs[2 * i]) {
            if (!pairs[2 * (distinct - 1) + 1])
                pairs[2 * (distinct - 1) + 1] = pairs[2 * i + 1];
            continue;
        }
        pairs[2 * distinct] = pairs[2 * i];
        pairs[2 * distinct + 1] = pairs[2 * i + 1];
        distinct++;
    }

    keys = rb->alloc((distinct ? distinct : 1) * KEY_UNITS * sizeof *keys);
    order = rb->alloc((distinct ? distinct : 1) * 4);
    built = rb->alloc((distinct ? distinct : 1) * 4);
    if (keys && order && built) {
        for (u32 i = 0; i < distinct; i++) {
            u32 sort = pairs[2 * i + 1], from = 1, k = 0;
            u16 *key = keys + i * KEY_UNITS;
            apple_pool_text(pool, sort ? sort : pairs[2 * i], text);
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
            built[i] = pairs[2 * order[i]];
    }
    apple_release_pools(db);

    rb->free(pairs);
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
    table_manager = manager;
    log_count("album-artists: ", distinct, " album artists");
    return BUILT;
}

static u32 global(u32 id)
{
    u32 slot = NIL;
    apple_find_global(SCOPE, RAINBOS_TAG_ID(id), &slot);
    return slot;
}

/* The C object of a native global, such as the screen controller. The lookup hands back the global's own object
 * with a reference added, so this releases it; the global keeps the object alive. */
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

/* The Album Artists item: what Artists' 0x83a and 0x83b do, with this title, this table and this on-enter
 * handler. It can't call 0x83b and then change the handler, because each on-enter handler set is a level of the
 * screen stack, and Menu would fall back from this one into Artists'. If the table can't be built, Artists opens
 * instead. */
static int open_album_artists(u32 receiver, u32 nargs, u32 *argv, u32 *result)
{
    u32 browse = native(G_BROWSE), controller = native(G_CONTROLLER), manager;
    enum build built = BUILT;
    (void)receiver, (void)nargs, (void)argv, (void)result;
    if (!browse || !controller)
        return 1;
    manager = word(browse + BROWSE_MANAGER);
    if (!table || table_manager != manager)
        built = build_table(manager);
    if (built != BUILT) {
        rb->log(built == NO_LIST ? "album-artists: no browse list to read the album artists from; opening Artists"
                                 : "album-artists: not enough memory for the table; opening Artists");
        call(F_ARTISTS, 0, 0);
        return 1;
    }
    STAND_IN_WORD(MANAGER_DB) = word(manager + MANAGER_DB);
    STAND_IN_WORD(MANAGER_TABLE) = (u32)table;
    STAND_IN_WORD(MANAGER_TABLE_LEN) = table_len;
    mode_manager = manager;
    mode = 1;
    apple_title_save(controller, TITLE_ELEMENT);
    apple_title(controller, TITLE_ELEMENT, label_id, TITLE_PROVIDER);
    apple_clear_key(controller, GROUP_3, KEY_3_10);
    apple_artists_count(browse);
    apple_on_enter(controller, RAINBOS_TAG_ID(enter_id));
    apple_on_return(controller, RAINBOS_TAG_ID(F_DEFAULT_KEYS));
    return 1;
}

/* What Artists' on-enter handler, 0x83c, does, with Menu going to this extension's back handler. */
static int enter_album_artists(u32 receiver, u32 nargs, u32 *argv, u32 *result)
{
    u32 controller = native(G_CONTROLLER), list = native(G_LIST), browse = native(G_BROWSE);
    u32 screen = TAG_INT(LIST_SCREEN);
    (void)receiver, (void)nargs, (void)argv, (void)result;
    if (!controller || !list || !browse)
        return 1;
    apple_browse_mode(browse, 1);
    apple_on_key(controller, GROUP_3, KEY_3_10, RAINBOS_TAG_ID(F_3_10));
    apple_on_key(controller, GROUP_3, KEY_MENU, RAINBOS_TAG_ID(back_id));
    apple_on_key(controller, GROUP_3, KEY_CLICK, RAINBOS_TAG_ID(F_CLICK));
    apple_on_key(controller, GROUP_2, KEY_2_6F, RAINBOS_TAG_ID(F_2_6F));
    apple_list_header(list, HEADER_VIEW);
    call(F_PUSH, 1, &screen);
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

static int in_mode(u32 manager) { return mode && manager == mode_manager; }

void on_artist_row_name(u32 *r)
{
    if (in_mode(r[0]))
        r[0] = STAND_IN;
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

/* The browse keep test has just read the track's artist to compare with the chosen one. While the mode is on,
 * hand it the track's album artist instead, read the same way from a record that holds only the database and the
 * album artist's index. r5 is the manager and r4 the node. */
void on_keep_artist(u32 *r)
{
    u32 sp = RAINBOS_SP(r), record, fake[RECORD_ARTIST / 4 + 1];
    struct entry *e;
    if (!in_mode(r[5]))
        return;
    record = word(r[4] + NODE_RECORD);
    e = find(record);
    if (!e || !e->album_artist)
        return;
    fake[0] = word(record);
    fake[RECORD_ARTIST / 4] = e->album_artist;
    apple_record_artist((u32)fake, (u32 *)(sp + SP_KEEP_TEXT), (u32 *)(sp + SP_KEEP_UNITS));
}

void rainbos_init(const struct rainbos_api *api)
{
    rb = api;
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

#elif !defined(RAINBOS_MODEL_IPOD_VIDEO_5G) && !defined(RAINBOS_MODEL_IPOD_VIDEO_5_5G)
#error "album-artists: no source for this model; build it with rainbos-tools' build_ext.py, which names the model"
#endif
