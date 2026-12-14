/* Up Next on the iPod Video's RetailOS 1.3 (ticket 0260): up_next.c's design on 1.3's player and list code, which is
 * 3.1.1's with the fields moved; up_next.c builds for every other model and this file for the Video. The addresses
 * are in rainbos-video's sdk/apple.ld.
 *
 * Holding Select on a song, an album or an artist opens Options (API 1.8), with Play Next, Play Last and Add to
 * On-The-Go. 1.3's player is a play list editor over the playing queue, and its add is the one Apple's add to
 * On-The-Go makes on On-The-Go: Play Last adds the row's songs at the end of the queue through it. For Play Next, the
 * hook on 0x93504, the copy each add makes of an entry, gives each copy the position after the playing entry, then
 * after the copy before it, so an album keeps its order.
 *
 * Up Next lists the entries after the playing one. Holding Select there opens Options with Clear Up Next, which
 * removes them with Apple's own remove, 0x95958. */

#if defined(RAINBOS_MODEL_IPOD_VIDEO_5G) || defined(RAINBOS_MODEL_IPOD_VIDEO_5_5G)

#include "rainbos.h"

typedef rainbos_u32 u32;
typedef unsigned short u16;

extern int apple_hold_add(u32 browser, int row);
extern int apple_player_add(u32 player, u32 browser, int row, u32 list, u32 order, u32 filter);
extern u32 apple_player_entry(u32 player, u32 position);
extern u32 apple_play_order(u32 browser);
extern u32 apple_browse_list(u32 browser);
extern u32 apple_browse_main(u32 browser);
extern void apple_browse_songs(u32 browser);
extern int apple_find_global(u32 scope, u32 tagged_id, u32 *slot);
extern void apple_store_ref(u32 *slot, u32 value);
extern void apple_pool_text(u32 pool, u32 index, u16 *buf);
extern void apple_hold_pools(u32 db);
extern void apple_release_pools(u32 db);
extern int apple_list_remove(u32 entry);
extern void apple_list_changed(u32 list);
extern void apple_on_key(u32 controller, u32 group, u32 code, u32 handler);
extern void apple_clear_key(u32 controller, u32 group, u32 code);

#define NIL 0x80000001u
#define SCOPE (*(volatile u32 *)APPLE_LD(apple_script_scope))
#define NATIVE_OBJECT 0x2c
#define G_BROWSE APPLE_LD(apple_global_browse)
#define G_CONTROLLER APPLE_LD(apple_global_controller)
#define G_LIST APPLE_LD(apple_global_list)
#define BROWSE_BROWSER 0x1c
#define LIST_SCREEN 0x24
#define VIEW_ID 0x1c

/* The player's fields, the browser's, a list's and an entry's; see apple.ld. */
#define PLAYER (*(volatile u32 *)APPLE_LD(apple_player))
#define PLAYER_QUEUE 4
#define PLAYER_POSITION 0x14
#define MAIN_OTG 0xce0
#define MAIN_DB 0xcf8
#define BROWSER_FILTER 0xc38
#define BROWSER_SONGS 0xc90
#define LIST_ROOT 0x28
#define LIST_FLAGS 0xec
#define LIST_SHUFFLED 1
#define ROOT_TRACKS 0x32
#define ENTRY_LIST 0
#define ENTRY_NEXT 8
#define ENTRY_PREVIOUS 0xc
#define ENTRY_TRACK 0x20
/* A track's database, and its title: an index into the database's title pool. */
#define TRACK_DB 0
#define TRACK_TITLE 0x28
#define DB_TITLE_POOL 0xb4

/* The queue counts its songs in a halfword, and Apple's copy never checks it. Stay well below the wrap. */
#define QUEUE_CAP 60000

/* Up Next finds a row's entry by walking the queue's links from the nearest of the last row asked for and up to
 * MARKS rows remembered while counting, one every 1 << mark_shift rows. */
#define MARKS 32u
#define TEXT_UNITS 256

/* The Music menu, and the action of its last item, Audiobooks, after which Up Next goes. */
#define MUSIC_MENU APPLE_LD(apple_menu_music)
#define AUDIOBOOKS_ACTION RAINBOS_TAG_ID(APPLE_LD(apple_function_audiobooks))

enum choice { PLAY_NEXT, PLAY_LAST };

static const struct rainbos_api *rb;

/* While a Play Next copy runs: the queue, the position the next copy goes to, {root, after}, and whether no copy
 * has gone yet. */
static u32 next_queue;
static u32 position[2];
static u32 next_first;

/* What Up Next shows: the entries after the playing one when it opened. Row 0 is marks[0]; marks[i] is row
 * i << mark_shift; the last row asked for was last_row, at last_entry. */
static u32 up_next_queue;
static u32 marks[MARKS];
static u32 mark_shift;
static u32 last_row, last_entry;
/* Whether Up Next is open, and how many of its own lists, Options and the question, are open over it. */
static u32 up_next_open, over_up_next;
static char text[3 * (TEXT_UNITS - 1) + 1];

static u32 word(u32 address) { return *(volatile u32 *)address; }

/* The C object of a native script global. The lookup adds a reference, which this releases. */
static u32 native(u32 id)
{
    u32 slot = NIL, object;
    apple_find_global(SCOPE, RAINBOS_TAG_ID(id), &slot);
    if (slot == NIL)
        return 0;
    object = word(slot + NATIVE_OBJECT) & ~1u;
    apple_store_ref(&slot, NIL);
    return object;
}

/* The playing entry, if songs can go after it: the player's queue is not On-The-Go, not shuffled, and holds the
 * entry at the playing position. Otherwise 0, and holding Select stays Apple's. */
static u32 playing_entry(u32 browser)
{
    u32 player = PLAYER, queue, main, entry;
    if (!player || !(queue = word(player + PLAYER_QUEUE)) || !word(queue + LIST_ROOT))
        return 0;
    main = browser ? apple_browse_main(browser) : 0;
    if (main && queue == word(main + MAIN_OTG))
        return 0;
    if (*(volatile unsigned char *)(queue + LIST_FLAGS) & LIST_SHUFFLED)
        return 0;
    entry = apple_player_entry(player, word(player + PLAYER_POSITION));
    if (!entry || word(entry + ENTRY_LIST) != queue)
        return 0;
    return entry;
}

static u32 playing_queue(u32 browser)
{
    u32 entry = playing_entry(browser);
    return entry ? word(entry + ENTRY_LIST) : 0;
}

static u32 queue_tracks(u32 queue)
{
    return *(volatile u16 *)(word(queue + LIST_ROOT) + ROOT_TRACKS);
}

/* Puts the held row's songs in the queue. Returns 0 if they all went in. */
static int add(u32 browser, int row, enum choice how)
{
    u32 playing = playing_entry(browser), queue, list = apple_browse_list(browser), songs = 1, before, order, filter;
    if (!playing || !list)
        return -1;
    queue = word(playing + ENTRY_LIST);
    if (row < 0) {
        apple_browse_songs(browser);
        songs = word(browser + BROWSER_SONGS);
    }
    before = queue_tracks(queue);
    if (!songs || before + songs > QUEUE_CAP)
        return -1;
    order = apple_play_order(browser);
    filter = *(volatile unsigned char *)(browser + BROWSER_FILTER);
    if (how == PLAY_NEXT) {
        position[0] = word(queue + LIST_ROOT);
        position[1] = playing;
        next_first = 1;
        next_queue = queue;
    }
    apple_player_add(PLAYER, browser, row, list, order, filter);
    next_queue = 0;
    return queue_tracks(queue) == before + songs ? 0 : -1;
}

/* Apple's copy is about to insert an entry at the end of the queue. During Play Next it goes after the playing
 * entry instead, or after the copy before it, which went straight after the entry before that. */
void on_append(u32 *r)
{
    if (!next_queue || r[1] != next_queue || r[2])
        return;
    if (!next_first)
        position[1] = word(position[1] + ENTRY_NEXT);
    next_first = 0;
    r[2] = (u32)position;
}

/* Options' rows, API 1.8: each applies while there is a queue to add to, and its choice closes Options. */
static const char *play_next_text(u32 browser, int row)
{
    (void)row;
    return playing_queue(browser) ? "Play Next" : 0;
}

static const char *play_last_text(u32 browser, int row)
{
    (void)row;
    return playing_queue(browser) ? "Play Last" : 0;
}

static const char *otg_text(u32 browser, int row)
{
    (void)row;
    return playing_queue(browser) ? "Add to On-The-Go" : 0;
}

static int done(int result)
{
    if (!result)
        rb->close_list();
    return result;
}

static int play_next(u32 browser, int row)
{
    return done(add(browser, row, PLAY_NEXT));
}

static int play_last(u32 browser, int row)
{
    return done(add(browser, row, PLAY_LAST));
}

/* Apple's own hold, which the core lets through while an option's choice runs. It returns 0 once added. */
static int add_to_otg(u32 browser, int row)
{
    return done(apple_hold_add(browser, row));
}

static const struct rainbos_option choices[] = {
    {play_next_text, play_next},
    {play_last_text, play_last},
    {otg_text, add_to_otg},
};

/* Up Next's entry for a row, walked from the nearer of the mark before it and the last row asked for. Apple asks
 * for the rows on screen in turn, so a step is mostly one link. */
static u32 up_next_entry(u32 row)
{
    u32 at = row >> mark_shift << mark_shift, e = marks[row >> mark_shift];
    if (last_entry && (last_row > row ? last_row - row : row - last_row) < row - at) {
        at = last_row;
        e = last_entry;
    }
    for (; e && at < row; at++)
        e = word(e + ENTRY_NEXT);
    for (; e && at > row; at--)
        e = word(e + ENTRY_PREVIOUS);
    last_row = row;
    last_entry = e;
    return e;
}

/* A track's title as UTF-8, from its UTF-16 in the title pool. */
static const char *up_next_text(unsigned row)
{
    u16 units[TEXT_UNITS];
    char *q = text;
    u32 e = up_next_entry(row), track, db;
    units[0] = 0;
    if (!e || !(track = word(e + ENTRY_TRACK)) || !(db = word(track + TRACK_DB)))
        return "";
    apple_hold_pools(db);
    apple_pool_text(db + DB_TITLE_POOL, word(track + TRACK_TITLE), units);
    apple_release_pools(db);
    for (u32 i = 1; i <= units[0] && i < TEXT_UNITS; i++) {
        u32 c = units[i];
        if (c >= 0xd800 && c < 0xe000)
            c = '?';
        if (c < 0x80) {
            *q++ = (char)c;
        } else if (c < 0x800) {
            *q++ = (char)(0xc0 | c >> 6);
            *q++ = (char)(0x80 | (c & 0x3f));
        } else {
            *q++ = (char)(0xe0 | c >> 12);
            *q++ = (char)(0x80 | (c >> 6 & 0x3f));
            *q++ = (char)(0x80 | (c & 0x3f));
        }
    }
    *q = 0;
    return text;
}

static void up_next_closed(void)
{
    up_next_open = 0;
}

static struct rainbos_list up_next_list = {0, 0, up_next_text, 0, up_next_closed};

static void over_closed(void)
{
    over_up_next--;
}

/* Clear Up Next: every entry after the playing one goes, by Apple's remove, which unlinks it from the queue and from
 * its track, takes it off the counts and frees it; then the queue tells its observers it changed, as Apple's editor
 * does after a remove. The playing song plays on to its end. */
static void clear_up_next(void)
{
    u32 browse = native(G_BROWSE), browser = browse ? word(browse + BROWSE_BROWSER) : 0, playing, main, db, e;
    if (browser && (playing = playing_entry(browser)) && word(playing + ENTRY_LIST) == up_next_queue
        && (main = apple_browse_main(browser)) && (db = word(main + MAIN_DB))) {
        apple_hold_pools(db);
        while ((e = word(playing + ENTRY_NEXT)) && !apple_list_remove(e))
            ;
        apple_release_pools(db);
        apple_list_changed(up_next_queue);
    }
    up_next_list.rows = 0;
    last_entry = 0;
}

enum answer { CANCEL, CLEAR, ANSWERS };
static const char *const ANSWER_TEXT[ANSWERS] = {"Cancel", "Clear"};

static const char *answer_text(unsigned row)
{
    return ANSWER_TEXT[row];
}

/* Either answer goes back to Up Next, past Options. */
static void answer(unsigned row)
{
    if (row == CLEAR)
        clear_up_next();
    rb->close_list();
    rb->close_list();
}

/* Apple's own questions, such as Reset All Settings, put Cancel first, where the highlight starts. */
static struct rainbos_list question = {0, ANSWERS, answer_text, answer, over_closed};

static const char *edit_text(unsigned row)
{
    (void)row;
    return "Clear Up Next";
}

static void edit(unsigned row)
{
    (void)row;
    if (!rb->open_list(&question))
        over_up_next++;
}

static struct rainbos_list edit_options = {0, 1, edit_text, edit, over_closed};

/* Whether the list showing is on one of the screens the core's lists show on: Artists', Albums', Genres' or
 * Playlists'. */
static int list_screen_showing(void)
{
    u32 list = native(G_LIST), view = list ? word(list + LIST_SCREEN) : 0;
    u32 id = view ? word(view + VIEW_ID) & 0xffff : 0;
    return id == APPLE_LD(apple_view_artists) || id == APPLE_LD(apple_view_albums) || id == APPLE_LD(apple_view_genres)
           || id == APPLE_LD(apple_view_playlists);
}

/* Holding Select in Up Next, which binds it while it shows: Options, over a row. */
static int hold_up_next(u32 receiver, u32 nargs, u32 *argv, u32 *result)
{
    (void)receiver, (void)nargs, (void)argv, (void)result;
    if (up_next_open && !over_up_next && up_next_list.rows && list_screen_showing() && !rb->open_list(&edit_options))
        over_up_next++;
    return 1;
}

static unsigned hold_id;

/* The Up Next item: the songs after the playing one, in the order they will play. */
static int open_up_next(u32 receiver, u32 nargs, u32 *argv, u32 *result)
{
    u32 n = 0, browse = native(G_BROWSE), browser = browse ? word(browse + BROWSE_BROWSER) : 0, controller, e;
    (void)receiver, (void)nargs, (void)argv, (void)result;
    mark_shift = 0;
    last_entry = 0;
    up_next_queue = 0;
    if (browser && (e = playing_entry(browser))) {
        up_next_queue = word(e + ENTRY_LIST);
        for (; (e = word(e + ENTRY_NEXT)); n++) {
            if (n == MARKS << mark_shift) {
                for (u32 i = 1; i < MARKS / 2; i++)
                    marks[i] = marks[2 * i];
                mark_shift++;
            }
            if (!(n & ((1u << mark_shift) - 1)))
                marks[n >> mark_shift] = e;
        }
    }
    up_next_list.rows = n;
    /* Opening it closes any lists left open, which counts them off over_up_next first. */
    if (!rb->open_list(&up_next_list) && (controller = native(G_CONTROLLER))) {
        up_next_open = 1;
        over_up_next = 0;
        /* Saved on Music, which gets it back when Menu returns there. */
        apple_clear_key(controller, RAINBOS_KEY_HOLD, RAINBOS_KEY_SELECT);
        apple_on_key(controller, RAINBOS_KEY_HOLD, RAINBOS_KEY_SELECT, RAINBOS_TAG_ID(hold_id));
    }
    return 1;
}

void rainbos_init(const struct rainbos_api *api)
{
    unsigned open_id;
    rb = api;
    up_next_list.title = api->register_string("Up Next");
    edit_options.title = api->register_string("Options");
    question.title = api->register_string("Clear Up Next");
    open_id = api->register_function(open_up_next);
    hold_id = api->register_function(hold_up_next);
    if (!edit_options.title || !up_next_list.title || !question.title || !open_id || !hold_id) {
        api->log("up-next: the core's tables are full");
        return;
    }
    if (!api->add_menu_item(MUSIC_MENU, AUDIOBOOKS_ACTION, RAINBOS_TAG_ID(open_id), up_next_list.title))
        api->log("up-next: Music ends with Up Next");
    for (u32 i = 0; i < sizeof choices / sizeof choices[0]; i++)
        if (api->add_option(RAINBOS_OPTION_UP_NEXT, &choices[i]))
            api->log("up-next: the core's options are full");
}

#elif !defined(RAINBOS_MODEL_IPOD_4G_MONO) && !defined(RAINBOS_MODEL_IPOD_MINI_2G) && !defined(RAINBOS_MODEL_IPOD_4G_COLOR) \
    && !defined(RAINBOS_MODEL_IPOD_3G)
#error "up-next: no source for this model; build it with rainbos-tools' build_ext.py, which names the model"
#endif
