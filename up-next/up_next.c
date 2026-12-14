/* Up Next: holding Select on a song, an album or an artist opens Options, whose Play Next and Play Last put its
 * songs in the playing queue, after the playing song or at the end, while the song plays on; Add to On-The-Go is
 * Apple's own hold. Tickets 0075, 0091, 0092 and 0093; the findings are
 * rainbos-4g's docs/research/up-next-queue.md (ticket 0067), and the design is in README.md.
 *
 * Every hold-Select add in Apple's browse lists ends in 0xb1cd4(manager, row), where the core opens Options with
 * the options extensions add (API 1.8); this adds Play Next, Play Last and Add to On-The-Go. A choice calls Apple's
 * own copy, 0x472f0 for a row or 0x48878 for the chosen album or artist, with the playing queue as the target
 * instead of On-The-Go. They append; for Play Next, the hook on 0x47ea4 gives each copy the position after the
 * playing entry, then after the copy before it, so an album keeps its order.
 *
 * Up Next lists the entries after the playing one. Holding Select there opens Options with Clear Up Next, ticket
 * 0092, which removes them with Apple's own remove, 0x515e0. */

#if defined(RAINBOS_MODEL_IPOD_4G_MONO) || defined(RAINBOS_MODEL_IPOD_MINI_2G) || defined(RAINBOS_MODEL_IPOD_4G_COLOR) \
    || defined(RAINBOS_MODEL_IPOD_3G)

#include "rainbos.h"

typedef rainbos_u32 u32;
typedef unsigned short u16;

extern int apple_hold_add(u32 manager, int row);
extern void apple_add_row(u32 manager, u32 list, u32 order, u32 filter, int row, u32 target);
extern void apple_add_all(u32 manager, u32 list, u32 order, u32 filter, u32 target);
extern void apple_count_all(u32 manager, u32 list, u32 one, u32 *count, u32 zero, u32 zero2);
extern u32 apple_play_order(u32 manager);
extern u32 apple_browse_list(u32 manager);
extern int apple_find_global(u32 scope, u32 tagged_id, u32 *slot);
extern void apple_store_ref(u32 *slot, u32 value);
extern void apple_pool_text(u32 pool, u32 index, u16 *buf);
extern void apple_hold_pools(u32 db);
extern void apple_release_pools(u32 db);
extern int apple_remove(u32 entry);
extern void apple_on_key(u32 controller, u32 group, u32 code, u32 handler);
extern void apple_clear_key(u32 controller, u32 group, u32 code);

#define NIL 0x80000001u
#define SCOPE (*(volatile u32 *)APPLE_LD(apple_script_scope))
#define NATIVE_OBJECT 0x2c
/* Apple's browse object, script global 0x9ad, and its manager; the screen controller, 0x99d; the list, 0x99e, and
 * its current screen, whose ID is at + 0x1c. The script IDs are 3.1.1's; each model's come from its sdk/apple.ld. */
#define G_BROWSE APPLE_LD(apple_global_browse)
#define G_CONTROLLER APPLE_LD(apple_global_controller)
#define BROWSE_MANAGER 0x1c
#define G_LIST APPLE_LD(apple_global_list)
#define LIST_SCREEN 0x20
#define VIEW_ID 0x1c

/* The manager's fields, the audio object's, a list's and an entry's; see apple.ld. */
#define MANAGER_QUEUE 0x44
#define MANAGER_OTG 0x48
#if defined(RAINBOS_MODEL_IPOD_3G)
/* 2.3's manager is 0x208 bytes smaller from + 0x5c on. It has no browse list function or filter: its add to
 * On-The-Go, apple_hold_add, reads the browse list's index at + 0x40 and the table of lists at + 0x870 itself, and
 * passes 0 for the filter. */
#define MANAGER_DB 0x868
#define MANAGER_LIST_INDEX 0x40
#define MANAGER_LISTS 0x870
#elif defined(RAINBOS_MODEL_IPOD_4G_MONO) || defined(RAINBOS_MODEL_IPOD_MINI_2G) || defined(RAINBOS_MODEL_IPOD_4G_COLOR)
#define MANAGER_DB 0xa70
#define MANAGER_FILTER 0xa78
#else
#error "up-next: no values for this model; build it with rainbos-tools' build_ext.py, which names the model"
#endif
#define PREFS_AUDIO 4
#define AUDIO_QUEUE 0x2a4
#define AUDIO_PLAYING 0x2a8
#define LIST_ROOT 0x24
#define LIST_ORDER 0xa8
#define LIST_FLAGS 0xe4
#define LIST_SHUFFLED 1
#define ORDER_LIST 1
/* The orders apple_play_order gives at an artist's row, by artist, album and track, and in the songs list the artist
 * opens to, by album and track. They differ for an album artist in Album Artists whose albums have other artists. */
#define ORDER_ARTISTS 7
#define ORDER_ARTIST_SONGS 6
#if defined(RAINBOS_MODEL_IPOD_3G)
/* 2.3 counts a list's songs in a word at + 0x2c of its root. Its count of what apple_add_all adds is inline in
 * apple_hold_add: the browse list's nodes in order 0x29 that apple_browse_keep keeps. */
#define ROOT_TRACKS 0x2c
#define ORDER_COUNT 0x29
#elif defined(RAINBOS_MODEL_IPOD_4G_MONO) || defined(RAINBOS_MODEL_IPOD_MINI_2G) || defined(RAINBOS_MODEL_IPOD_4G_COLOR)
#define ROOT_TRACKS 0x2e
#else
#error "up-next: no values for this model; build it with rainbos-tools' build_ext.py, which names the model"
#endif
#define ENTRY_LIST 0
#define ENTRY_NEXT 8
#define ENTRY_PREVIOUS 0xc
#define ENTRY_TRACK 0x20
/* A track's title: an index into the database's title pool. */
#define TRACK_TITLE 0x24
#define DB_TITLE_POOL 0xb0

/* The queue counts its songs in a halfword, and Apple's copy never checks it. Stay well below the wrap. */
#define QUEUE_CAP 60000

/* Up Next finds a row's entry by walking the queue's links from the nearest of the last row asked for and up to
 * MARKS rows remembered while counting, one every 1 << mark_shift rows. */
#define MARKS 32u
#define TEXT_UNITS 256

/* The Music menu, and the action of its last item, Audiobooks, after which Up Next goes. */
#define MUSIC_MENU APPLE_LD(apple_menu_music) /* 3.1.1's 0x25ee */
#define AUDIOBOOKS_ACTION RAINBOS_TAG_ID(APPLE_LD(apple_function_audiobooks)) /* 3.1.1's 0x812 */

enum choice { PLAY_NEXT, PLAY_LAST };

static const struct rainbos_api *rb;

/* While a Play Next copy runs: the queue, the position the next copy goes to, {root, after}, and whether no copy
 * has gone yet. */
static u32 next_queue;
static u32 position[2];
static u32 next_first;

/* What Up Next shows: the entries after the playing one when it opened, and the database they name. Row 0 is
 * marks[0]; marks[i] is row i << mark_shift; the last row asked for was last_row, at last_entry. */
static u32 up_next_db;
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

/* The queue the player is playing from, if songs can go in it: not On-The-Go itself, not shuffled, played in its
 * list's order, and holding the playing entry. Otherwise 0, and holding Select stays Apple's. */
static u32 playing_queue(u32 manager)
{
    u32 queue = word(manager + MANAGER_QUEUE), prefs = word(manager), audio, playing;
    if (!queue || queue == word(manager + MANAGER_OTG) || !word(queue + LIST_ROOT) || !prefs)
        return 0;
    audio = word(prefs + PREFS_AUDIO);
    if (!audio || word(audio + AUDIO_QUEUE) != queue)
        return 0;
    playing = word(audio + AUDIO_PLAYING);
    if (!playing || word(playing + ENTRY_LIST) != queue)
        return 0;
    if ((word(queue + LIST_FLAGS) & LIST_SHUFFLED) || word(queue + LIST_ORDER) != ORDER_LIST)
        return 0;
    return queue;
}

#if defined(RAINBOS_MODEL_IPOD_3G)
extern u32 apple_browse_nth(u32 list, u32 order, u32 filter, u32 i);
extern int apple_browse_keep(u32 manager, u32 node);

static u32 queue_tracks(u32 queue)
{
    return word(word(queue + LIST_ROOT) + ROOT_TRACKS);
}

/* The browse list the held row is in, as apple_hold_add finds it. */
static u32 browse_list(u32 manager)
{
    u32 i = word(manager + MANAGER_LIST_INDEX);
    return i == 0xffffffffu ? 0 : word(word(manager + MANAGER_LISTS) + 4 * i);
}

/* How many songs apple_add_all adds, as apple_hold_add counts them. */
static u32 count_all(u32 manager, u32 list)
{
    u32 db = word(manager + MANAGER_DB), n = word(word(list + LIST_ROOT) + ROOT_TRACKS), songs = 0, node;
    apple_hold_pools(db);
    for (u32 i = 0; i < n; i++)
        if ((node = apple_browse_nth(list, ORDER_COUNT, 0, i)) && apple_browse_keep(manager, node))
            songs++;
    apple_release_pools(db);
    return songs;
}
#elif defined(RAINBOS_MODEL_IPOD_4G_MONO) || defined(RAINBOS_MODEL_IPOD_MINI_2G) || defined(RAINBOS_MODEL_IPOD_4G_COLOR)
static u32 queue_tracks(u32 queue)
{
    return *(volatile u16 *)(word(queue + LIST_ROOT) + ROOT_TRACKS);
}
#else
#error "up-next: no values for this model; build it with rainbos-tools' build_ext.py, which names the model"
#endif

/* Puts the held row's songs in the queue. Returns 0 if they all went in. */
static int add(u32 manager, int row, enum choice how)
{
#if defined(RAINBOS_MODEL_IPOD_3G)
    u32 queue = playing_queue(manager), list = browse_list(manager), songs = 1, before, order, filter = 0;
    if (!queue || !list)
        return -1;
    if (row < 0)
        songs = count_all(manager, list);
#elif defined(RAINBOS_MODEL_IPOD_4G_MONO) || defined(RAINBOS_MODEL_IPOD_MINI_2G) || defined(RAINBOS_MODEL_IPOD_4G_COLOR)
    u32 queue = playing_queue(manager), list = apple_browse_list(manager), songs = 1, before, order, filter;
    if (!queue || !list)
        return -1;
    if (row < 0)
        apple_count_all(manager, list, 1, &songs, 0, 0);
#else
#error "up-next: no values for this model; build it with rainbos-tools' build_ext.py, which names the model"
#endif
    before = queue_tracks(queue);
    if (!songs || before + songs > QUEUE_CAP)
        return -1;
    order = apple_play_order(manager);
    if (row < 0 && order == ORDER_ARTISTS)
        order = ORDER_ARTIST_SONGS;
#if defined(RAINBOS_MODEL_IPOD_4G_MONO) || defined(RAINBOS_MODEL_IPOD_MINI_2G) || defined(RAINBOS_MODEL_IPOD_4G_COLOR)
    filter = *(volatile unsigned char *)(manager + MANAGER_FILTER);
#elif defined(RAINBOS_MODEL_IPOD_3G)
#else
#error "up-next: no values for this model; build it with rainbos-tools' build_ext.py, which names the model"
#endif
    if (how == PLAY_NEXT) {
        position[0] = word(queue + LIST_ROOT);
        position[1] = word(word(word(manager) + PREFS_AUDIO) + AUDIO_PLAYING);
        next_first = 1;
        next_queue = queue;
    }
    if (row < 0)
        apple_add_all(manager, list, order, filter, queue);
    else
        apple_add_row(manager, list, order, filter, row, queue);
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
static const char *play_next_text(u32 manager, int row)
{
    (void)row;
    return playing_queue(manager) ? "Play Next" : 0;
}

static const char *play_last_text(u32 manager, int row)
{
    (void)row;
    return playing_queue(manager) ? "Play Last" : 0;
}

static const char *otg_text(u32 manager, int row)
{
    (void)row;
    return playing_queue(manager) ? "Add to On-The-Go" : 0;
}

static int done(int result)
{
    if (!result)
        rb->close_list();
    return result;
}

static int play_next(u32 manager, int row)
{
    return done(add(manager, row, PLAY_NEXT));
}

static int play_last(u32 manager, int row)
{
    return done(add(manager, row, PLAY_LAST));
}

/* Apple's own hold, which the core lets through while an option's choice runs. */
static int add_to_otg(u32 manager, int row)
{
    return done(apple_hold_add(manager, row));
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
    u32 e = up_next_entry(row);
    units[0] = 0;
    if (!e)
        return "";
    apple_hold_pools(up_next_db);
    apple_pool_text(up_next_db + DB_TITLE_POOL, word(word(e + ENTRY_TRACK) + TRACK_TITLE), units);
    apple_release_pools(up_next_db);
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
 * its track, takes it off the counts, drops the order caches and frees it. The playing song plays on to its end. */
static void clear_up_next(void)
{
    u32 browse = native(G_BROWSE), manager = browse ? word(browse + BROWSE_MANAGER) : 0, playing, db, e;
    if (manager && playing_queue(manager) == up_next_queue) {
        playing = word(word(word(manager) + PREFS_AUDIO) + AUDIO_PLAYING);
        db = word(manager + MANAGER_DB);
        apple_hold_pools(db);
        while ((e = word(playing + ENTRY_NEXT)) && !apple_remove(e))
            ;
        apple_release_pools(db);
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
    u32 n = 0, browse = native(G_BROWSE), manager = browse ? word(browse + BROWSE_MANAGER) : 0, controller;
    (void)receiver, (void)nargs, (void)argv, (void)result;
    mark_shift = 0;
    last_entry = 0;
    up_next_queue = 0;
    if (manager && (up_next_queue = playing_queue(manager))) {
        u32 e = word(word(word(manager) + PREFS_AUDIO) + AUDIO_PLAYING);
        up_next_db = word(manager + MANAGER_DB);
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

#elif !defined(RAINBOS_MODEL_IPOD_VIDEO_5G) && !defined(RAINBOS_MODEL_IPOD_VIDEO_5_5G)
#error "up-next: no source for this model; build it with rainbos-tools' build_ext.py, which names the model"
#endif
