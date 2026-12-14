/* Quick Scroll: spinning the wheel fast in Songs, Artists, Albums, Genres or Composers shows the letter of the
 * highlighted row large over the list, and each step of the wheel then jumps to the first row of the next letter, or
 * back a letter, as on the 5G. Slowing down or stopping returns to ordinary scrolling on the row reached. Ticket 0104;
 * ipod-enhanced's Quick Scroll (MIT) showed the way on the same firmware.
 *
 * It changes three of Apple's list paths and nothing else. A hook on the list wheel handler sees each wheel event
 * after Apple's acceleration, and follows the timing of Apple's own Quick Scroll on the 5.5G, firmware 1.3. While
 * letter mode is off it lets every event through, and it turns letter mode on when Apple's multiplier reaches 8 and
 * the event takes the highlight to another letter. The multiplier doubles after about half a second of fast turning
 * and every 350 ms after that, and starts again after a pause or a reversal, so this takes about 1.2 s of spinning
 * fast, within the 1 to 1.6 s the 5.5G takes. The 5.5G's own test, 0x23a514, asks for an event's positions times its
 * multiplier to reach 64; that depends on how many positions the wheel reports in an event, which the 4G's wheel may
 * not match, so a time does the same work here. In letter mode it divides the event's positions, Apple's multiplier
 * undone, by four and keeps the remainder for the next event, and any whole four moves one letter: never more than
 * one a wheel event, however big, as on the 5.5G. Letter mode ends 600 ms after the wheel last moved, since the 4G's
 * wheel may not report the finger lifting, which ends it on the 5.5G, or at an event slower than Apple accelerates.
 * The list's draw method, a vtable word, draws the letter after Apple draws the list, and its event method, another,
 * takes the timer that ends letter mode.
 *
 * It keeps no index. The letter of a row comes from the row's text, asked of the list's commander as the list asks for
 * it to draw, by the rules Apple's own sort follows, so the letters run in the list's order: a jump finds the next
 * change of letter by a doubling search and then a binary one, some 30 row lookups in 20,000 songs. Memory per row:
 * none. Album Artists, which shows its list on Artists' screen through Apple's row path, works the same. */

#include "rainbos.h"

typedef rainbos_u32 u32;
typedef unsigned char u8;

extern u32 apple_list_event(u32 list, u32 event);
extern void apple_list_draw(u32 list, u32 model, u32 clip);
extern void apple_list_to_top(u32 list, u32 row);
extern void apple_view_invalidate(u32 view);
extern u32 apple_view_shown(u32 view);
extern u32 apple_view_find(u32 view, u32 kind);
extern void apple_wheel_click(u32 rows);
extern u32 apple_ms(void);
extern void apple_timer_init(u32 owner, u32 *timer, u32 zero);
extern void apple_timer_period(u32 *timer, u32 ms);
extern void apple_timer_start(u32 *timer);
extern void apple_timer_stop(u32 *timer);
extern void apple_gc_clip(u32 view, u32 rect);
extern void apple_gc_new(u32 *gc);
extern void apple_gc_view(u32 view, u32 *gc);
extern void apple_gc_colour(u32 *gc, const u32 *rgb);
extern void apple_gc_fill(u32 *gc, const int *rect);
extern void apple_gc_done(u32 *gc, u32 zero);

/* Apple's list view and the words of its vtable this replaces, which hold offsets from the vtable. */
#define LIST_VTABLE APPLE_LD(apple_list_vtable)
#define SLOT_EVENT 0x24
#define SLOT_DRAW 0x60
#define LIST_COMMANDER 0x14
#define LIST_COUNT_ID 0x1c
#define LIST_CONTENT 0x58
#ifdef RAINBOS_MODEL_IPOD_4G_COLOR
/* 1.2.1's list view has a word more before + 0x78: its draw, wheel and to-top code reads each field below 4 later. */
#define LIST_VISIBLE 0x7c
#define LIST_CURSOR 0x94
#define LIST_FIRST 0xa0
#define LIST_ROWS 0xa4
#define LIST_WENT 0xa8
#define LIST_ACCEL 0xe8
#else
#define LIST_VISIBLE 0x78
#define LIST_CURSOR 0x90
#define LIST_FIRST 0x9c
#define LIST_ROWS 0xa0
#define LIST_WENT 0xa4
#define LIST_ACCEL 0xe4
#endif
#define LIST_SELECT 0x120
#define CURSOR_ROW 0x11c

/* The wheel accelerator a list keeps. */
#define ACCEL_MULTIPLIER 0xc
#define ACCEL_MOVED 0x10
#define ACCEL_SLOWEST 0x28
/* Letter mode starts once Apple has doubled the multiplier three times, after about 1.2 s of fast turning. */
#define ENTER_MULTIPLIER 8
/* In letter mode four wheel positions make a letter, as the 5.5G counts them. */
#define LETTER_POSITIONS 4

/* The commander answers a row's text through its vtable + 0x68; Apple's own answers are UTF-8 in its + 0x1520. */
#define COMMANDER_ROW_TEXT 0x68
#define COMMANDER_SCRATCH 0x1520
#define COMMANDER_MANAGER 0x1c
#define TYPE_STR 0x53747220u
/* Songs shows the whole library in title order only when the browse manager's order is 4 and it filters by no
 * artist, album, genre or composer; the same list shows an album's songs in track order. */
#define MANAGER_ORDER 0xa74
#define ORDER_TITLE 4
static const unsigned short manager_filters[] = {0x70, 0x270, 0x470, 0x670};

/* The lists, by the ID of their count, and the string ID their rows answer to. Songs has no All row. */
#define SONGS 0x3301
#define ARTISTS 0x3304
static const unsigned short count_ids[] = {SONGS, 0x3302, 0x3303, ARTISTS, 0x3305};
#ifdef RAINBOS_MODEL_IPOD_4G_COLOR
static const unsigned short row_ids[] = {0x336f, 0x3372, 0x3373, 0x3374, 0x3375};
#else
static const unsigned short row_ids[] = {0x3367, 0x336a, 0x336b, 0x336c, 0x336d};
#endif
#define LISTS (sizeof count_ids / sizeof count_ids[0])

/* Lists of fewer names than this scroll as on stock. */
#define MIN_NAMES 32
/* Letter mode ends this long after the wheel's last movement. */
#define HIDE_MS 600

#define TIMER_EVENT 0x74696d65u /* 'time' */
#define EVENT_TYPE 4
#define EVENT_PART 0xd00
#define PART_TIMER 8
#define TIMER_WORDS 10
#define TIMERS 8

/* The letter's box: a white square with a black border, the glyph four pixels to a dot. */
#define BOX 40
#define BORDER 2
#define DOT 4
#define GLYPH_W 5
#define GLYPH_H 7

/* Set once both vtable words are this extension's. */
static int on;

/* Letter mode: the list it is on, or 0; the letter showing, or 0 until the next draw reads it; the wheel positions
 * left over from the last step, fewer than four either way; and when the wheel last moved. */
static struct {
    u32 list, row_id, count_id, letter, last_ms;
    int travel;
} mode;

/* A timer for each list that has used letter mode. Lists are built at boot and live as long as the player runs. */
static struct {
    u32 list;
    u32 timer[TIMER_WORDS];
} timers[TIMERS];

static u32 word(u32 address) { return *(volatile u32 *)address; }

static u32 method(u32 object, u32 slot) { return word(object) + word(word(object) + slot); }

/* A timer's address as Apple's timers take it. 1.2.1's never fire for a timer named by its address in the alias at 0,
 * where an extension is linked; through SDRAM's own window they do (seen in rainbow-emu). */
#ifdef RAINBOS_MODEL_IPOD_4G_COLOR
#define SDRAM_WINDOW 0x10000000u
#define TIMER(t) ((u32 *)((u32)(t) | SDRAM_WINDOW))
#else
#define TIMER(t) (t)
#endif

static u32 *timer_for(u32 list)
{
    u32 i;
    for (i = 0; i < TIMERS && timers[i].list; i++)
        if (timers[i].list == list)
            return TIMER(timers[i].timer);
    if (i == TIMERS)
        return 0;
    timers[i].list = list;
    apple_timer_init(list, TIMER(timers[i].timer), 0);
    return TIMER(timers[i].timer);
}

static u32 cursor_row(u32 list)
{
    u32 cursor = word(list + LIST_CURSOR);
    return ((u32(*)(u32))method(cursor, CURSOR_ROW))(cursor);
}

/* A row's text as the list shows it, zero-terminated UTF-8, good until the next row is asked for; or 0. */
static const char *row_text(u32 list, u32 row_id, u32 row)
{
    u32 commander = word(list + LIST_COMMANDER), out = 0;
    if (!((int (*)(u32, u32, u32, u32, u32 *))method(commander, COMMANDER_ROW_TEXT))(commander, TYPE_STR, row_id,
                                                                                      row, &out))
        return 0;
    return (const char *)out;
}

/* Initial letters of U+00C0 to U+017F without their accents, as Apple's sort files them; '#' for the two signs. */
static const char latin1[] = "AAAAAAACEEEEIIIIDNOOOOO#OUUUUYTSAAAAAAACEEEEIIIIDNOOOOO#OUUUUYTY";
static const char latin_a[] = "AAAAAACCCCCCCCDDDDEEEEEEEEEEGGGGGGGGHHHHIIIIIIIIIIIIJJKKKLLLLLLLLLLNNNNNNNNNOOOOOOOORRRRRR"
                              "SSSSSSSSTTTTTTUUUUUUUUUUUUWWYYYZZZZZZS";

static int is_the(const u8 *s)
{
    return (s[0] | 0x20) == 't' && (s[1] | 0x20) == 'h' && (s[2] | 0x20) == 'e' && s[3] == ' ';
}

/* The letter a row files under in Apple's sort of a list: its first letter, without case or accent. Names that start
 * with a digit, punctuation or anything else sort before A, and show '#'. Apple's Artists sort, and Album Artists',
 * pass over a leading "The ". */
static u32 letter_of(const char *text, u32 count_id)
{
    const u8 *s = (const u8 *)text;
    u32 c;
    if (!s)
        return '#';
    while (*s == ' ')
        s++;
    if (count_id == ARTISTS && is_the(s)) {
        s += 4;
        while (*s == ' ')
            s++;
    }
    c = *s;
    if (c >= 'a' && c <= 'z')
        return c - 0x20;
    if (c >= 'A' && c <= 'Z')
        return c;
    if ((c & 0xe0) == 0xc0 && (s[1] & 0xc0) == 0x80) {
        c = (c & 0x1f) << 6 | (s[1] & 0x3f);
        if (c >= 0xc0 && c < 0x100)
            return (u8)latin1[c - 0xc0];
        if (c >= 0x100 && c < 0x180)
            return (u8)latin_a[c - 0x100];
    }
    return '#';
}

static u32 row_letter(u32 list, u32 row)
{
    if (row == word(list + LIST_FIRST) && mode.count_id != SONGS)
        return '#'; /* All */
    return letter_of(row_text(list, mode.row_id, row), mode.count_id);
}

/* The first row after `from` whose letter is not `letter`, or `end` if there is none. The letters run in the list's
 * order, so a doubling search brackets the change and a binary search finds it. */
static u32 next_change(u32 list, u32 from, u32 end, u32 letter)
{
    u32 same = from, other = end, step = 1;
    while (same + step < end) {
        if (row_letter(list, same + step) != letter) {
            other = same + step;
            break;
        }
        same += step;
        step <<= 1;
    }
    while (other - same > 1) {
        u32 mid = same + (other - same) / 2;
        if (row_letter(list, mid) == letter)
            same = mid;
        else
            other = mid;
    }
    return other;
}

/* The first row of the run of `letter` that ends at `from`. */
static u32 run_start(u32 list, u32 first, u32 from, u32 letter)
{
    u32 same = from, other = first, step = 1, found = 0;
    while (same >= first + step) {
        if (row_letter(list, same - step) != letter) {
            other = same - step;
            found = 1;
            break;
        }
        same -= step;
        step <<= 1;
    }
    if (!found) {
        if (row_letter(list, first) == letter)
            return first;
        other = first;
    }
    while (same - other > 1) {
        u32 mid = other + (same - other) / 2;
        if (row_letter(list, mid) == letter)
            same = mid;
        else
            other = mid;
    }
    return same;
}

/* Which of the five lists this is, and whether it shows Apple's own rows, in the order Apple sorted them, with enough
 * names for letters. An extension's list on the same screens answers from its own text, not Apple's scratch. */
static int eligible(u32 list, u32 *row_id, u32 *count_id)
{
    u32 id = word(list + LIST_COUNT_ID) & 0xffff, first = word(list + LIST_FIRST), rows = word(list + LIST_ROWS);
    u32 commander = word(list + LIST_COMMANDER), i, out = 0, names;
    if (!commander || !word(list + LIST_CURSOR))
        return 0;
    for (i = 0; i < LISTS && count_ids[i] != id; i++)
        ;
    if (i == LISTS || rows <= first)
        return 0;
    names = rows - first - (id == SONGS ? 0 : 1);
    if (names < MIN_NAMES)
        return 0;
    if (id == SONGS) {
        u32 manager = word(commander + COMMANDER_MANAGER);
        if (!manager || word(manager + MANAGER_ORDER) != ORDER_TITLE)
            return 0;
        for (u32 f = 0; f < sizeof manager_filters / sizeof manager_filters[0]; f++)
            if (*(volatile unsigned short *)(manager + manager_filters[f]))
                return 0;
    }
    if (!((int (*)(u32, u32, u32, u32, u32 *))method(commander, COMMANDER_ROW_TEXT))(commander, TYPE_STR, row_ids[i],
                                                                                      first + 1, &out) ||
        out != commander + COMMANDER_SCRATCH)
        return 0;
    *row_id = row_ids[i];
    *count_id = id;
    return 1;
}

static void leave(void)
{
    u32 list = mode.list, *timer;
    if (!list)
        return;
    mode.list = 0;
    if ((timer = timer_for(list)))
        apple_timer_stop(timer);
    apple_view_invalidate(list);
}

static void keep_alive(u32 list)
{
    u32 *timer = timer_for(list);
    mode.last_ms = apple_ms();
    if (timer) {
        apple_timer_period(timer, HIDE_MS);
        apple_timer_start(timer);
    }
}

/* One step of the wheel in letter mode: on to the first row of the next letter, or back to the first row of this
 * letter, or of the one before when already there. The row goes to the top of the list, as near as the last page,
 * which Apple keeps full, lets it. */
static void step(u32 list, int way)
{
    u32 first = word(list + LIST_FIRST), end = word(list + LIST_ROWS), row = cursor_row(list), target = row;
    u32 letter = row_letter(list, row);
    if (way > 0) {
        target = next_change(list, row, end, letter);
        if (target >= end)
            target = row;
    } else if (row > first) {
        u32 start = run_start(list, first, row, letter);
        target = start < row ? start : run_start(list, first, row - 1, row_letter(list, row - 1));
    }
    if (target == row)
        return;
    *(volatile u32 *)(list + LIST_WENT) = (u32)way;
    ((void (*)(u32, u32))method(list, LIST_SELECT))(list, target);
    apple_list_to_top(list, target);
    apple_wheel_click(1);
    mode.letter = row_letter(list, target);
    apple_view_invalidate(list);
}

/* Whether moving the highlight by `rows` takes it to another letter. */
static int changes_letter(u32 list, int rows)
{
    int first = (int)word(list + LIST_FIRST), end = (int)word(list + LIST_ROWS), row = (int)cursor_row(list);
    int target = row + rows;
    if (target >= end)
        target = end - 1;
    if (target < first)
        target = first;
    return row_letter(list, (u32)target) != row_letter(list, (u32)row);
}

/* The wheel has moved a list by r[5] rows, Apple's acceleration done, and is about to move it. */
void on_wheel(u32 *r)
{
    u32 list = r[4], accel, speed = r[6], row_id, count_id, multiplier;
    int moved, sum;
    if (!on || word(list) != LIST_VTABLE || !(accel = word(list + LIST_ACCEL)))
        return;
    if (mode.list && mode.list != list)
        leave();
    /* Apple's own test for a wheel too slow to accelerate. */
    if (!speed || speed > word(accel + ACCEL_SLOWEST)) {
        leave();
        return;
    }
    if (!mode.list) {
        if (!r[5] || word(accel + ACCEL_MULTIPLIER) < ENTER_MULTIPLIER || !eligible(list, &row_id, &count_id))
            return;
        mode.row_id = row_id;
        mode.count_id = count_id;
        if (!changes_letter(list, (int)r[5]))
            return;
        /* This event moves the list as on stock; the letter is the row it lands on, read when the list draws. */
        mode.list = list;
        mode.letter = 0;
        mode.travel = 0;
        keep_alive(list);
        apple_view_invalidate(list);
        return;
    }
    /* The event's wheel positions, which Apple multiplied by a power of two. */
    moved = (int)word(accel + ACCEL_MOVED);
    for (multiplier = word(accel + ACCEL_MULTIPLIER); multiplier > 1; multiplier >>= 1)
        moved = moved < 0 ? -(-moved >> 1) : moved >> 1;
    r[5] = 0;
    keep_alive(list);
    /* As the 5.5G does: divide by four, keep the remainder, and move one letter for any whole four, however many. */
    sum = mode.travel + moved;
    mode.travel = sum % LETTER_POSITIONS;
    if (sum / LETTER_POSITIONS)
        step(list, sum > 0 ? 1 : -1);
}

static int is_timer_event(u32 list, u32 event)
{
    u32 part;
    for (u32 i = 0; i < TIMERS && timers[i].list; i++)
        if (timers[i].list == list) {
            if (word(event + EVENT_TYPE) != TIMER_EVENT || !(part = apple_view_find(event, EVENT_PART)))
                return 0;
            return word(part + PART_TIMER) == (u32)TIMER(timers[i].timer);
        }
    return 0;
}

static u32 list_event(u32 list, u32 event)
{
    if (is_timer_event(list, event)) {
        if (mode.list == list)
            leave();
        return 1;
    }
    return apple_list_event(list, event);
}

/* 5 by 7 dots, a row a byte, high bit on the left: A to Z, then #. */
static const u8 glyphs[27][GLYPH_H] = {
    {14, 17, 17, 31, 17, 17, 17}, {30, 17, 17, 30, 17, 17, 30}, {14, 17, 16, 16, 16, 17, 14},
    {28, 18, 17, 17, 17, 18, 28}, {31, 16, 16, 30, 16, 16, 31}, {31, 16, 16, 30, 16, 16, 16},
    {14, 17, 16, 23, 17, 17, 15}, {17, 17, 17, 31, 17, 17, 17}, {14, 4, 4, 4, 4, 4, 14},
    {7, 2, 2, 2, 2, 18, 12},      {17, 18, 20, 24, 20, 18, 17}, {16, 16, 16, 16, 16, 16, 31},
    {17, 27, 21, 21, 17, 17, 17}, {17, 17, 25, 21, 19, 17, 17}, {14, 17, 17, 17, 17, 17, 14},
    {30, 17, 17, 30, 16, 16, 16}, {14, 17, 17, 17, 21, 18, 13}, {30, 17, 17, 30, 20, 18, 17},
    {15, 16, 16, 14, 1, 1, 30},   {31, 4, 4, 4, 4, 4, 4},       {17, 17, 17, 17, 17, 17, 14},
    {17, 17, 17, 17, 17, 10, 4},  {17, 17, 17, 21, 21, 21, 10}, {17, 17, 10, 4, 10, 17, 17},
    {17, 17, 10, 4, 4, 4, 4},     {31, 1, 2, 4, 8, 16, 31},     {10, 10, 31, 10, 31, 10, 10},
};

static void fill(u32 *gc, int top, int left, int bottom, int right)
{
    int rect[4] = {top, left, bottom, right};
    apple_gc_fill(gc, rect);
}

/* The letter, centred on the part of the list that shows, drawn after Apple has drawn the list. */
static void draw_letter(u32 list, u32 clip)
{
    static const u32 black = 0, white = 0xffffff;
    const int *visible = (const int *)(list + LIST_VISIBLE), *content = (const int *)(list + LIST_CONTENT);
    u32 gc[17], glyph;
    int top, left;
    if (visible[2] - visible[0] < BOX || visible[3] - visible[1] < BOX)
        return;
    if (!mode.letter)
        mode.letter = row_letter(list, cursor_row(list));
    glyph = mode.letter >= 'A' && mode.letter <= 'Z' ? mode.letter - 'A' : 26;
    top = visible[0] - content[0] + (visible[2] - visible[0] - BOX) / 2;
    left = visible[1] - content[1] + (visible[3] - visible[1] - BOX) / 2;
    apple_gc_clip(list, clip);
    apple_gc_new(gc);
    apple_gc_view(list, gc);
    apple_gc_colour(gc, &black);
    fill(gc, top, left, top + BOX, left + BOX);
    apple_gc_colour(gc, &white);
    fill(gc, top + BORDER, left + BORDER, top + BOX - BORDER, left + BOX - BORDER);
    apple_gc_colour(gc, &black);
    top += (BOX - GLYPH_H * DOT) / 2;
    left += (BOX - GLYPH_W * DOT) / 2;
    for (int y = 0; y < GLYPH_H; y++)
        for (int x = 0; x < GLYPH_W; x++) {
            int run = x;
            if (!(glyphs[glyph][y] & 16 >> x))
                continue;
            while (run + 1 < GLYPH_W && glyphs[glyph][y] & 16 >> (run + 1))
                run++;
            fill(gc, top + y * DOT, left + x * DOT, top + (y + 1) * DOT, left + (run + 1) * DOT);
            x = run;
        }
    apple_gc_done(gc, 0);
}

static void list_draw(u32 list, u32 model, u32 clip)
{
    /* A timer event the event queue dropped must not leave the letter up. */
    if (mode.list == list && apple_ms() - mode.last_ms > 2 * HIDE_MS)
        leave();
    apple_list_draw(list, model, clip);
    if (mode.list == list && apple_view_shown(list))
        draw_letter(list, clip);
}

void rainbos_init(const struct rainbos_api *api)
{
    if (api->patch_word(LIST_VTABLE + SLOT_EVENT, (u32)apple_list_event - LIST_VTABLE,
                        (u32)list_event - LIST_VTABLE) ||
        api->patch_word(LIST_VTABLE + SLOT_DRAW, (u32)apple_list_draw - LIST_VTABLE, (u32)list_draw - LIST_VTABLE)) {
        api->log("quick-scroll: Apple's list methods are not stock; letters left off");
        return;
    }
    on = 1;
    api->log("quick-scroll: fast spins in Songs, Artists, Albums, Genres and Composers jump by letter");
}
