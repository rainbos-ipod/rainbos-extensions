/* Balance: the headphones' left and right levels set apart, in Settings, on the iPod mini 2G (ticket 0232).
 *
 * The mini's WM8711 has a headphone gain for each ear, registers 2 (R2) and 3 (R3), 1 dB a step with 0x79 at 0 dB
 * and mute below 0x30. 1.4.1 uses one: its headphone gain, the codec driver's mode 2 (0x146440), writes R2 with the
 * LRHPBOTH bit, so both ears get the same gain. The hook at site_balance_hp_left sees that value just before Apple
 * sends it. With a balance set, it sends R3 itself first, through Apple's register write, and clears LRHPBOTH from
 * Apple's R2 value, so each ear gets its own gain. The ear the balance moves away from is turned down by the step's
 * decibels; the other keeps Apple's gain. Balance only ever turns an ear down, and both writes go through Apple's
 * register write, where Volume Limit's cap applies to every headphone register: the two together never pass the
 * limit.
 *
 * The balance lives in two alternating files, RainbOS\balance0.set and balance1.set, so a torn write leaves the
 * previous one. */

#include "rainbos.h"

typedef rainbos_u32 u32;
typedef unsigned short u16;
typedef unsigned char u8;

extern void *apple_current_volume(void);
extern int apple_open(void *vol, const char *path, int mode);
extern int apple_read(int fd, void *buf, u32 len);
extern int apple_write(int fd, const void *buf, u32 len);
extern int apple_close(int fd);
extern u32 apple_volume_set(u32 audio, u32 level, u32 balance, u32 force);
extern int apple_wm8711_write(u32 driver, u32 reg, u32 value);

#define OPEN_READ 1
#define OPEN_WRITE 2
/* GPIO C2 is low on FireWire power and D3 high on USB power; the core writes nothing then, and nor does this. */
#define GPIOC_INPUT (*(volatile u32 *)0x6000d038)
#define GPIOD_INPUT (*(volatile u32 *)0x6000d03c)

/* Apple's interface object: + 0x18 the preferences object, whose + 4 is the audio object and + 0xb48 the volume
 * ceiling, 256 or 216 on EU players, or lower with Volume Limit. The audio object holds the preferences object at
 * + 0, the level at + 0x2770, Apple's balance at + 0x2774 and the playing entry at + 0x2a8. */
#define INTERFACE (*(volatile u32 *)APPLE_LD(apple_interface))
#define INTERFACE_PREFS 0x18
#define PREFS_AUDIO 4
#define PREFS_CEILING 0xb48
#define AUDIO_LEVEL 0x2770
#define AUDIO_BALANCE 0x2774
#define AUDIO_PLAYING 0x2a8
/* The codec driver: at + 0xb the number of its right headphone register, R3, and at + 0x74 the last R2 gain mode 2
 * wrote, which it skips a write on. */
#define DRIVER_HP_RIGHT 0xb
#define DRIVER_HP_CACHE 0x74
#define CACHE_NONE 0xffffffffu
/* A headphone register value: bits 0 to 6 the gain, below 0x30 mute; bit 7 zero cross; bit 8 the other ear too. */
#define GAIN_BITS 0x7f
#define GAIN_MUTE_BELOW 0x30
#define BOTH 0x100
/* The handler gets the saved r0 to r12 and lr; the stack the site runs on starts after them. Mode 2 keeps the R2
 * value as a half-word at its sp + 4, and the driver in r4. */
#define SAVED_WORDS 14
#define SITE_VALUE 4
#define SITE_DRIVER 4

/* The rows, top to bottom: the sound moves from the left to the right as the wheel turns clockwise. A row names the
 * ear turned down and by how many decibels; below 0 the right ear, above 0 the left. */
#define ROWS 15
#define CENTER 7
static const signed char step_db[ROWS] = {-12, -9, -6, -4, -3, -2, -1, 0, 1, 2, 3, 4, 6, 9, 12};
static const char *const label[ROWS] = {"Right -12 dB", "Right -9 dB", "Right -6 dB", "Right -4 dB", "Right -3 dB",
                                        "Right -2 dB",  "Right -1 dB", "Center",      "Left -1 dB",  "Left -2 dB",
                                        "Left -3 dB",   "Left -4 dB",  "Left -6 dB",  "Left -9 dB",  "Left -12 dB"};

/* The chosen row's mark: U+221A, which Apple's font draws as the check mark of Mac menus; it has no U+2713. */
#define MARK " \xe2\x88\x9a"

/* The files: a magic word, a generation and its complement, the step in dB as a signed word and its complement. */
#define MAGIC 0x314c4252u /* "RBL1" */
#define FILE_WORDS 5
static const char *const path[2] = {"RainbOS\\balance0.set", "RainbOS\\balance1.set"};

static const struct rainbos_api *rb;
static u32 balance = CENTER, balance_saved = CENTER;
/* The step the hook applies, 0 for Center. */
static volatile int step_now;
/* The codec driver, from the hook's first call; 0 before it. */
static volatile u32 driver;
/* The slot holding the newest good copy, or 2 for none, and its generation. */
static u32 newest = 2, generation;
static unsigned value_id[ROWS];
static char row[ROWS][20];

static u32 word(u32 address) { return *(volatile u32 *)address; }

static u32 prefs(void)
{
    u32 i = INTERFACE;
    return i ? word(i + INTERFACE_PREFS) : 0;
}

/* The register Apple's mode 2 makes of the level at Apple's ceiling, without the trim: the highest gain a track with
 * no volume adjustment gets, and with Volume Limit its cap, since Volume Limit lowers the ceiling to its level. */
static u32 ceiling_gain(void)
{
    u32 p = prefs(), v = (p ? word(p + PREFS_CEILING) : 256) / 2;
    if (v > 127)
        v = 127;
    return 0x3e + 59 * v / 121;
}

/* The ear turned down: the gain Apple sends, no higher than the ceiling's, less the step, so that when Volume Limit
 * caps the louder ear of a boosted track the balance still holds below the cap. Never below 0x30, mute. */
static u32 turned_down(u32 gain, int step)
{
    u32 top = ceiling_gain(), g = gain > top ? top : gain, s = (u32)(step < 0 ? -step : step);
    return g < GAIN_MUTE_BELOW + s ? GAIN_MUTE_BELOW : g - s;
}

/* Mode 2 is about to send R2 the left input's gain with LRHPBOTH: with a balance set, R3 gets its own gain first and
 * R2 loses LRHPBOTH. A mute, and Center, go to the codec as Apple wrote them. */
void on_hp_left(u32 *r)
{
    volatile u16 *value = (volatile u16 *)((u32)(r + SAVED_WORDS) + SITE_VALUE);
    u32 v = *value, gain = v & GAIN_BITS, d = r[SITE_DRIVER], left = gain, right = gain, keep = v & ~(BOTH | GAIN_BITS);
    int step = step_now;
    driver = d;
    if (!step || gain < GAIN_MUTE_BELOW || !(v & BOTH))
        return;
    if (step < 0)
        right = turned_down(gain, step);
    else
        left = turned_down(gain, step);
    apple_wm8711_write(d, *(volatile u8 *)(d + DRIVER_HP_RIGHT), keep | right);
    *value = (u16)(keep | left);
}

static u32 row_of(int step)
{
    for (u32 i = 0; i < ROWS; i++)
        if (step_db[i] == step)
            return i;
    return ROWS;
}

/* Reads one slot: 1 and its generation and row if it holds a good copy, 0 if not, 2 if it is missing. */
static u32 read_slot(u32 slot, u32 *gen, u32 *r)
{
    u32 f[FILE_WORDS];
    int fd = apple_open(apple_current_volume(), path[slot], OPEN_READ);
    u32 good;
    if (fd < 0)
        return 2;
    good = apple_read(fd, f, sizeof f) == (int)sizeof f && f[0] == MAGIC && f[1] == ~f[2] && f[3] == ~f[4] &&
           row_of((int)f[3]) < ROWS;
    apple_close(fd);
    if (good) {
        *gen = f[1];
        *r = row_of((int)f[3]);
    }
    return good;
}

/* The newest good copy, by generation; a generation that has wrapped still counts as newer. Returns 1 when a slot
 * held something that is not a good copy. */
static u32 load(void)
{
    u32 gen[2], r[2], got[2], damaged = 0;
    for (u32 s = 0; s < 2; s++) {
        got[s] = read_slot(s, &gen[s], &r[s]);
        damaged |= got[s] == 0;
    }
    for (u32 s = 0; s < 2; s++)
        if (got[s] == 1 && (newest == 2 || (int)(gen[s] - generation) > 0)) {
            newest = s;
            generation = gen[s];
            balance = r[s];
        }
    return damaged;
}

/* Writes the balance to the slot that does not hold the newest good copy, so a torn write leaves that copy. Returns
 * 1 if it reached the file. On external power it stays in memory, as the core's writes do. */
static u32 save(void)
{
    u32 slot = newest == 0 ? 1 : 0, gen = generation + 1, s = (u32)(int)step_db[balance];
    u32 f[FILE_WORDS] = {MAGIC, gen, ~gen, s, ~s};
    int fd, wrote;
    if (!(GPIOC_INPUT & 0x04) || (GPIOD_INPUT & 0x08))
        return 0;
    fd = apple_open(apple_current_volume(), path[slot], OPEN_WRITE);
    if (fd < 0)
        return 0;
    wrote = apple_write(fd, f, sizeof f) == (int)sizeof f;
    apple_close(fd);
    if (wrote) {
        newest = slot;
        generation = gen;
    }
    return wrote;
}

/* A new balance reaches the codec. Mode 2's cache is spoiled whenever the driver is known, so that its next write
 * goes through though the gain it gets has not changed: mode 2 stores the gain there before the hook runs, so a
 * cache left alone would skip the next song's write, and the new balance with it. While a song plays, Apple's
 * volume path runs again at once with force set, with the level and balance Apple holds; otherwise the next play
 * writes the gain. */
static void reach_codec(void)
{
    u32 p = prefs(), audio = p ? word(p + PREFS_AUDIO) : 0, d = driver;
    if (!d)
        return;
    *(volatile u32 *)(d + DRIVER_HP_CACHE) = CACHE_NONE;
    if (!audio || word(audio) != p || !word(audio + AUDIO_PLAYING))
        return;
    apple_volume_set(audio, word(audio + AUDIO_LEVEL), word(audio + AUDIO_BALANCE), 1);
}

static unsigned value(void)
{
    return value_id[balance];
}

static const char *row_text(unsigned r)
{
    return row[r];
}

static void format_rows(void)
{
    for (u32 r = 0; r < ROWS; r++) {
        const char *p = label[r];
        char *q = row[r];
        while (*p)
            *q++ = *p++;
        if (r == balance)
            for (const char *m = MARK; *m; m++)
                *q++ = *m;
        *q = 0;
    }
}

/* Select on a row: the balance applies at once, to what is playing too. */
static void choose(unsigned r)
{
    u32 was = balance;
    if (r >= ROWS || r == was)
        return;
    balance = r;
    step_now = step_db[r];
    reach_codec();
    format_rows();
    rb->redraw_row(was);
    rb->redraw_row(r);
}

/* Menu, or any other way out of the list: save once, if the balance changed. */
static void closed(void)
{
    if (balance == balance_saved)
        return;
    if (save())
        balance_saved = balance;
    else
        rb->log("balance: the balance changed, not saved");
}

static struct rainbos_list list = {0, ROWS, row_text, choose, closed};

static int open_list(u32 receiver, u32 nargs, u32 *argv, u32 *result)
{
    (void)receiver, (void)nargs, (void)argv, (void)result;
    format_rows();
    rb->open_list(&list);
    return 1;
}

static void log_balance(void)
{
    static char line[48] = "balance: Balance after Sound Check, ";
    char *p = line;
    const char *l = label[balance];
    while (*p)
        p++;
    while (*l)
        *p++ = *l++;
    *p = 0;
    rb->log(line);
}

void rainbos_init(const struct rainbos_api *api)
{
    unsigned fn, shown;
    u32 damaged;
    rb = api;
    damaged = load();
    balance_saved = balance;
    fn = api->register_function(open_list);
    list.title = api->register_string("Balance");
    shown = api->register_value(value);
    for (u32 i = 0; i < ROWS; i++)
        if (!(value_id[i] = api->register_string(label[i])))
            fn = 0;
    if (!fn || !list.title || !shown || api->add_setting(RAINBOS_SETTING_SOUND_CHECK, RAINBOS_TAG_ID(fn), list.title, shown)) {
        api->log("balance: no room for the Settings item; Balance left at Center");
        balance = CENTER;
        return;
    }
    if (damaged && newest == 2)
        api->log("balance: RainbOS\\balance0.set and balance1.set hold no good copy; Balance at Center");
    step_now = step_db[balance];
    log_balance();
}
